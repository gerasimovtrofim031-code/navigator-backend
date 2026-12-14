from datetime import datetime, timedelta, timezone
import httpx
from app.config import settings
from app.models.schemas import GeoPoint, Maneuver, Route, RouteOptions


async def request_osrm_route(base_url: str, points: list[GeoPoint], params: dict) -> dict:
    coords = ";".join(f"{point.lon},{point.lat}" for point in points)
    url = f"{base_url.rstrip('/')}/route/v1/driving/{coords}"
    async with httpx.AsyncClient(timeout=settings.osrm_timeout_seconds) as client:
        response = await client.get(url, params=params)
        # NoRoute, NoSegment и InvalidValue тоже возвращаются в JSON.
        if response.status_code != 400:
            response.raise_for_status()
        return response.json()


async def snap_points_to_road(points: list[GeoPoint]) -> list[GeoPoint]:
    """Строит дорожную геометрию между точками, чтобы демо-сегменты шли по дорогам."""
    data = await request_osrm_route(
        settings.osrm_base_url,
        points,
        {"overview": "full", "geometries": "geojson", "steps": "false"},
    )
    if data.get("code") != "Ok" or not data.get("routes"):
        raise ValueError("OSRM не построил геометрию сегмента")
    return [GeoPoint(lon=lon, lat=lat) for lon, lat in data["routes"][0]["geometry"]["coordinates"]]


def _format_instruction(maneuver_type: str, modifier: str | None, road_name: str | None) -> str:
    road_part = f" на {road_name}" if road_name else ""
    if maneuver_type == "depart":
        return f"Начните движение{road_part}"
    if maneuver_type == "arrive":
        return "Вы прибыли в точку назначения"
    if maneuver_type in ("roundabout", "rotary"):
        return f"Проезжайте кольцо{road_part}"

    directions = {
        "left": "Поверните налево",
        "sharp left": "Резко поверните налево",
        "slight left": "Плавный поворот налево",
        "right": "Поверните направо",
        "sharp right": "Резко поверните направо",
        "slight right": "Плавный поворот направо",
        "straight": "Продолжайте движение прямо",
        "uturn": "Развернитесь",
    }
    base = directions.get(modifier or "", "Следуйте по маршруту")
    return f"{base}{road_part}"


async def fetch_osrm_routes(
    start: GeoPoint,
    destination: GeoPoint,
    options: RouteOptions,
) -> list[Route]:
    params = {
        "overview": "full",
        "geometries": "geojson",
        "steps": "true",
        "alternatives": "true" if options.alternatives_count > 0 else "false",
    }

    data = await request_osrm_route(settings.osrm_base_url, [start, destination], params)

    if data.get("code") != "Ok" or not data.get("routes"):
        return []

    now = datetime.now(timezone.utc)
    max_routes = 1 + options.alternatives_count
    routes: list[Route] = []

    for idx, raw in enumerate(data["routes"][:max_routes]):
        geometry = [
            GeoPoint(lat=pt[1], lon=pt[0])
            for pt in raw["geometry"]["coordinates"]
        ]

        maneuvers: list[Maneuver] = []
        for leg in raw.get("legs", []):
            for step in leg.get("steps", []):
                loc = step["maneuver"]["location"]
                m_type = step["maneuver"].get("type", "continue")
                m_mod = step["maneuver"].get("modifier")
                road_name = step.get("name") or None
                maneuvers.append(
                    Maneuver(
                        type=m_type,
                        location=GeoPoint(lat=loc[1], lon=loc[0]),
                        instruction=_format_instruction(m_type, m_mod, road_name),
                        distanceToNextMeters=float(step.get("distance", 0.0)),
                    )
                )

        duration_sec = float(raw.get("duration", 0.0))
        routes.append(
            Route(
                id=f"osrm-route-{idx + 1}",
                geometry=geometry,
                maneuvers=maneuvers,
                distanceMeters=float(raw.get("distance", 0.0)),
                durationSeconds=duration_sec,
                eta=now + timedelta(seconds=duration_sec),
                trafficSampledAt=None,
            )
        )

    return routes
