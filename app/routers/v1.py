import logging
from datetime import datetime, timedelta, timezone
from math import cos, hypot, radians

import httpx
from fastapi import APIRouter, Query, Request, Response

from app.config import settings
from app.models.contract import (
    Address, EventsResponse, HealthResponse, Language, Point, RatingRequest, RatingResponse, ReverseResponse,
    RouteProgressRequest, RouteProgressResponse, RouteRequest, RouteResponse,
    SearchResponse, SearchResult, SourceStatus, TrafficResponse,
)
from app.models.schemas import GeoPoint
from app.services import geocoder, live_routes, snapshots, traffic_fixtures
from app.services.simulation import Flow
from app.services.contract_http import error_response
from app.services.regional_catalog import active_catalog
from app.services.sochi_seed import search_places


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1")
Bounds = tuple[float, float, float, float]
CATALOG_LOADED_AT = datetime.now(timezone.utc)


def parse_bbox(value: str) -> Bounds:
    west, south, east, north = map(float, value.split(","))
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("Недопустимая область")
    return west, south, east, north


def contains(bounds: Bounds, point: GeoPoint) -> bool:
    west, south, east, north = bounds
    return west <= point.lon <= east and south <= point.lat <= north


def invalid(request: Request, message: str):
    return error_response(request.state.request_id, 422, "validation_failed", message)


@router.get("/search", response_model=SearchResponse)
def search(
    request: Request,
    q: str = Query(max_length=200),
    bbox: str | None = None,
    limit: int = Query(10, ge=1, le=20),
    lang: Language = "ru",
):
    catalog = active_catalog()
    try:
        bounds = parse_bbox(bbox) if bbox is not None else catalog.bounds
    except ValueError:
        return error_response(request.state.request_id, 400, "bad_request", "Некорректный bbox")
    query = q.strip()
    if query and len(query) < 2:
        return error_response(request.state.request_id, 400, "bad_request", "Введите хотя бы два символа")
    if path := geocoder.database():
        return SearchResponse(requestId=request.state.request_id, results=geocoder.search(path, query, bounds, limit))
    places = search_places(catalog.places, query) if query else []
    results = [
        SearchResult(id=place.id, title=place.title, subtitle=place.subtitle, point=Point.from_point(place.location))
        for place in places
        if contains(catalog.bounds, place.location) and contains(bounds, place.location)
    ]
    return SearchResponse(requestId=request.state.request_id, results=results[:limit])


@router.get("/reverse", response_model=ReverseResponse)
def reverse(
    request: Request,
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
    lang: Language = "ru",
):
    point = GeoPoint(lat=lat, lon=lon)
    catalog = active_catalog()
    if not contains(catalog.bounds, point):
        return invalid(request, f"Точка вне зоны поиска: {catalog.city}")
    if path := geocoder.database():
        label = geocoder.reverse(path, point) or f"{lat:.6f}, {lon:.6f}"
        return ReverseResponse(
            requestId=request.state.request_id, point=Point.from_point(point),
            address=Address(formatted=label, city=catalog.city if lang == "ru" else catalog.city_en),
        )
    lon_scale = 111_195 * cos(radians(lat))

    def distance(place):
        return hypot((place.location.lon - lon) * lon_scale, (place.location.lat - lat) * 111_195)

    nearest = min(catalog.places, key=distance, default=None)
    if nearest is not None and distance(nearest) <= 50:
        label = nearest.subtitle or nearest.title
    elif nearest is not None and distance(nearest) <= 1_500:
        label = f"Рядом: {nearest.title}" if lang == "ru" else f"Near {nearest.title}"
    else:
        label = f"{lat:.6f}, {lon:.6f}"
    return ReverseResponse(
        requestId=request.state.request_id,
        point=Point.from_point(point),
        address=Address(formatted=label, city=catalog.city if lang == "ru" else catalog.city_en),
    )


@router.post("/routes", response_model=RouteResponse)
async def routes(request: Request, payload: RouteRequest):
    try:
        points = [point.to_point() for point in (payload.origin, *payload.waypoints, payload.destination)]
    except ValueError:
        return invalid(request, "Координаты выходят за допустимые пределы")
    catalog = active_catalog()
    if not all(contains(catalog.bounds, point) for point in points):
        logger.warning("routing outcome=outside_region")
        return RouteResponse(
            requestId=request.state.request_id, routes=[],
            noRouteReason=f"Точки вне зоны маршрутизации: {catalog.city}",
        )
    departure_at = payload.options.departure_at
    if departure_at is not None and departure_at.utcoffset() is None:
        return invalid(request, "Укажите часовой пояс времени отправления")
    try:
        results = await live_routes.build_live_routes(points, payload.options)
    except live_routes.UnsupportedRoutingOptions:
        return invalid(request, "Для этого профиля маршрутизации настройки недоступны")
    except (httpx.HTTPError, live_routes.RoutingUnavailable, KeyError, ValueError, TypeError) as exc:
        live_routes.osrm_online = False
        outcome = "timeout" if isinstance(exc, httpx.TimeoutException) else "provider_error"
        logger.warning("routing outcome=%s error=%s", outcome, type(exc).__name__)
        return error_response(
            request.state.request_id, 503, "upstream_unavailable", "Построение маршрута временно недоступно", True,
        )
    if not results:
        logger.warning("routing outcome=no_route")
    return RouteResponse(
        requestId=request.state.request_id,
        routes=results,
        noRouteReason=None if results else "Маршрут между выбранными точками не найден",
    )


@router.post("/routes/{route_id}/progress", response_model=RouteProgressResponse)
def route_progress(request: Request, route_id: str, position: RouteProgressRequest):
    route = live_routes.get_route(route_id)
    if route is None:
        logger.warning("progress outcome=expired_or_unknown")
        return error_response(request.state.request_id, 404, "not_found", "Маршрут не найден или истёк")
    return live_routes.match_progress(route, position, request.state.request_id)


@router.post("/routes/{route_id}/rating", response_model=RatingResponse)
def rate_trip(request: Request, route_id: str, payload: RatingRequest):
    stars = live_routes.rate_trip(route_id, payload.stars)
    if stars is None:
        return error_response(request.state.request_id, 404, "not_found", "Маршрут не найден или истёк")
    return RatingResponse(requestId=request.state.request_id, stars=stars)


@router.get("/traffic", response_model=TrafficResponse)
def traffic(request: Request, response: Response, bbox: str, zoom: int = Query(ge=8, le=18)):
    try:
        bounds = parse_bbox(bbox)
    except ValueError:
        return error_response(request.state.request_id, 400, "bad_request", "Некорректный bbox")
    now = datetime.now(timezone.utc)
    if settings.simulate_traffic or traffic_fixtures.enabled():
        sampled_at, expires_at = traffic_fixtures.window(now)
        segments = (list(Flow(now).visible(bounds, zoom)) if settings.simulate_traffic
                    else traffic_fixtures.visible_segments(bounds))
        response.headers["X-Navigator-Traffic-Source"] = "fixture"
        return TrafficResponse(
            requestId=request.state.request_id,
            sampledAt=sampled_at,
            expiresAt=expires_at,
            coverage=traffic_fixtures.coverage_for(segments),
            features=[traffic_fixtures.to_feature(segment, zoom, sampled_at, expires_at) for segment in segments],
        )
    data, _ = snapshots.load("traffic", now)
    if data:
        features = []
        for feature in snapshots.measured(data, now):
            if not snapshots.visible(feature.geometry, bounds):
                continue
            if zoom <= 10:
                coords = feature.geometry.coordinates
                geometry = feature.geometry.model_copy(update={"coordinates": [coords[0], coords[-1]]})
                feature = feature.model_copy(update={"geometry": geometry})
            features.append(feature)
        return TrafficResponse(
            requestId=request.state.request_id, sampledAt=data.sampled_at, expiresAt=data.expires_at,
            coverage=data.coverage if any(f.properties.coverage for f in features) else 0, features=features,
        )
    return TrafficResponse(
        requestId=request.state.request_id,
        sampledAt=now,
        expiresAt=now + timedelta(seconds=settings.traffic_ttl_seconds),
        coverage=0,
        features=[],
    )


@router.get("/events", response_model=EventsResponse)
def events(request: Request, bbox: str, at: datetime | None = None):
    try:
        bounds = parse_bbox(bbox)
    except ValueError:
        return error_response(request.state.request_id, 400, "bad_request", "Некорректный bbox")
    if at is not None and at.utcoffset() is None:
        return invalid(request, "Укажите часовой пояс времени запроса")
    now = datetime.now(timezone.utc)
    data, _ = snapshots.load("events", now)
    works = None
    if settings.active_region == "moscow" and settings.osm_roadworks_path:
        works, _ = snapshots.load_file("osm", settings.osm_roadworks_path, now)
    when = at or now
    features = [
        item for source in (data, works) if source for item in source.features
        if item.properties.valid_from <= when
        and (not item.properties.valid_to or when < item.properties.valid_to)
        and snapshots.visible(item.geometry, bounds)
    ]
    if not data and not features:
        if settings.app_env == "dev" and not settings.simulate_traffic and not settings.events_snapshot_path:
            return EventsResponse(requestId=request.state.request_id, generatedAt=now, features=[])
        return error_response(request.state.request_id, 500, "upstream_unavailable", "Нет свежих данных о событиях", True)
    return EventsResponse(requestId=request.state.request_id, generatedAt=(data or works).generated_at, features=features)


@router.get("/health", response_model=HealthResponse)
def health(request: Request):
    now = datetime.now(timezone.utc)
    catalog = active_catalog()
    city = catalog.city
    index = geocoder.database()
    last_route = live_routes.last_success_at
    if live_routes.osrm_online is None:
        route_state = "unknown"
    else:
        route_state = "ok" if live_routes.osrm_online else "offline"
    if settings.simulate_traffic:
        flow = Flow(now)
        traffic_source = SourceStatus(
            id="traffic", state="ok", lastSuccessAt=flow.stamp,
            freshnessSeconds=int((now - flow.stamp).total_seconds()),
            coverageRatio=1, note=f"Имитация пробок: {city}. Покрытие модельной сети, без живых замеров.",
        )
    elif traffic_fixtures.enabled():
        sampled_at, expires_at = traffic_fixtures.window(now)
        traffic_source = SourceStatus(
            id="traffic",
            state="stale" if expires_at <= now else "ok",
            lastSuccessAt=sampled_at,
            freshnessSeconds=int((now - sampled_at).total_seconds()),
            coverageRatio=traffic_fixtures.coverage_for(traffic_fixtures.active_segments()),
            note=f"Тестовые данные пробок: {city}",
        )
    else:
        _, traffic_source = snapshots.load("traffic", now)
    _, event_source = snapshots.load("events", now)
    if settings.active_region == "moscow" and settings.osm_roadworks_path:
        works, _ = snapshots.load_file("osm", settings.osm_roadworks_path, now)
        if works:
            note = f"Стройки OSM: срез {works.generated_at:%d.%m.%Y}. "
            event_source.note = note + (event_source.note or "Оперативные события подключены")
    return HealthResponse(
        requestId=request.state.request_id,
        checkedAt=now,
        coverageRatio=traffic_source.coverage_ratio or 0,
        sources=[
            SourceStatus(
                id="routes",
                state=route_state,
                lastSuccessAt=last_route,
                freshnessSeconds=int((now - last_route).total_seconds()) if last_route else None,
                note="ETA с имитацией пробок" if settings.simulate_traffic else "Маршруты по дорожной сети без учёта пробок",
            ),
            traffic_source,
            event_source,
            SourceStatus(
                id="geocoder",
                state="ok",
                lastSuccessAt=CATALOG_LOADED_AT,
                note=f"Локальный каталог мест: {city}; адреса доступны около известных точек",
            ) if catalog.places else SourceStatus(
                id="geocoder", state="ok", lastSuccessAt=datetime.fromtimestamp(index.stat().st_mtime, timezone.utc),
                note=f"Адреса и организации OpenStreetMap: {city}",
            ) if index and index.is_file() else SourceStatus(
                id="geocoder", state="offline", note=f"Геокодер не подключён: {city}",
            ),
        ],
    )
