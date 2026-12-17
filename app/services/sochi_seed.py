from datetime import datetime, timedelta, timezone
import asyncio
import math
import re
from time import monotonic

import httpx

from app.models.schemas import (
    CoverageLevel,
    DataSourceStatus,
    EventSeverity,
    FreshnessStatus,
    GeoPoint,
    Maneuver,
    PlaceItem,
    RoadEvent,
    Route,
    TrafficSegment,
)
from app.services.osrm_router import snap_points_to_road

SOCHI_PLACES: list[PlaceItem] = [
    PlaceItem(
        id="sochi-station",
        title="Ж/Д вокзал Сочи",
        subtitle="ул. Горького, 56, Центральный район",
        location=GeoPoint(lat=43.5916, lon=39.7316),
        category="transport",
    ),
    PlaceItem(
        id="sochi-seaport",
        title="Морской порт Сочи",
        subtitle="ул. Войкова, 1, Центральный район",
        location=GeoPoint(lat=43.5806, lon=39.7192),
        category="landmark",
    ),
    PlaceItem(
        id="sochi-riviera",
        title="Парк «Ривьера»",
        subtitle="ул. Егорова, 1, Центральный район",
        location=GeoPoint(lat=43.5911, lon=39.7145),
        category="park",
    ),
    PlaceItem(
        id="sochi-matsesta",
        title="Мацеста (бальнеологический курорт)",
        subtitle="Курортный проспект / Мацестинская ул., Хостинский район",
        location=GeoPoint(lat=43.5535, lon=39.7968),
        category="resort",
    ),
    PlaceItem(
        id="sochi-khosta",
        title="Хоста (центр / ж/д станция)",
        subtitle="ул. Платановая, Хостинский район",
        location=GeoPoint(lat=43.5129, lon=39.8654),
        category="district",
    ),
    PlaceItem(
        id="sochi-adler-center",
        title="Центр Адлера",
        subtitle="ул. Кирова, Адлерский район",
        location=GeoPoint(lat=43.4285, lon=39.9267),
        category="district",
    ),
    PlaceItem(
        id="sochi-adler-airport",
        title="Аэропорт Сочи (Адлер)",
        subtitle="Адлерский район, аэропорт",
        location=GeoPoint(lat=43.4499, lon=39.9566),
        category="airport",
    ),
    PlaceItem(
        id="sochi-sirius",
        title="Сириус / Олимпийский парк",
        subtitle="Олимпийский проспект, пгт Сириус",
        location=GeoPoint(lat=43.4046, lon=39.9564),
        category="landmark",
    ),
    PlaceItem(
        id="sochi-krasnaya-polyana",
        title="Красная Поляна",
        subtitle="ул. Защитников Кавказа, горный кластер",
        location=GeoPoint(lat=43.6836, lon=40.2587),
        category="resort",
    ),
    PlaceItem(
        id="sochi-rosa-khutor",
        title="Роза Хутор",
        subtitle="наб. Лаванда, Эстосадок / Красная Поляна",
        location=GeoPoint(lat=43.6629, lon=40.3204),
        category="resort",
    ),
]


def _haversine_meters(a: GeoPoint, b: GeoPoint) -> float:
    earth_radius = 6_371_000.0
    lat1 = math.radians(a.lat)
    lat2 = math.radians(b.lat)
    dlat = math.radians(b.lat - a.lat)
    dlon = math.radians(b.lon - a.lon)
    h = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    return 2 * earth_radius * math.asin(min(1.0, math.sqrt(h)))


# Дорожная геометрия демо-сегментов: успешный снаппинг кэшируется на процесс,
# после сбоя OSRM повторная попытка не чаще раза в минуту.
_snapped_geometry: dict[str, list[GeoPoint]] = {}
_snap_retry_at: dict[str, float] = {}
SNAP_RETRY_SECONDS = 60.0


async def _road_geometry(segment_id: str, fallback: list[GeoPoint]) -> list[GeoPoint]:
    cached = _snapped_geometry.get(segment_id)
    if cached is not None:
        return cached
    if _snap_retry_at.get(segment_id, 0.0) > monotonic():
        return fallback
    try:
        snapped = await snap_points_to_road([fallback[0], fallback[-1]])
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        _snap_retry_at[segment_id] = monotonic() + SNAP_RETRY_SECONDS
        return fallback
    _snapped_geometry[segment_id] = snapped
    return snapped


class NavigatorStateStore:
    """Хранит текущее состояние пробок, событий и свежести данных в памяти."""

    def __init__(self) -> None:
        self.last_updated_at: datetime = datetime.now(timezone.utc)
        self.force_stale: bool = False

    def refresh_now(self) -> None:
        self.last_updated_at = datetime.now(timezone.utc)
        self.force_stale = False

    def make_stale(self, age_seconds: int = 300) -> None:
        self.last_updated_at = datetime.now(timezone.utc) - timedelta(seconds=age_seconds)
        self.force_stale = True

    def freshness(self, ttl_seconds: int) -> FreshnessStatus:
        age = (datetime.now(timezone.utc) - self.last_updated_at).total_seconds()
        if self.force_stale or age > ttl_seconds:
            return FreshnessStatus.STALE
        return FreshnessStatus.FRESH

    def get_health_status(self, ttl_seconds: int) -> DataSourceStatus:
        segments_count = 3
        covered_count = 2
        state = self.freshness(ttl_seconds)
        return DataSourceStatus(
            lastSuccessAt=self.last_updated_at,
            freshness=state,
            coverageRatio=round(covered_count / segments_count, 2),
            safeErrorMessage=(
                "Данные дорожной обстановки устарели — выполните обновление"
                if state == FreshnessStatus.STALE
                else None
            ),
        )

    async def get_traffic_segments(self, ttl_seconds: int) -> list[TrafficSegment]:
        sampled_at = self.last_updated_at
        expires_at = sampled_at + timedelta(seconds=ttl_seconds)
        kurortny_geometry, adler_geometry, polyana_geometry = await asyncio.gather(
            _road_geometry("seg-kurortny-center", [
                GeoPoint(lat=43.5905, lon=39.7295),
                GeoPoint(lat=43.5760, lon=39.7440),
                GeoPoint(lat=43.5620, lon=39.7610),
            ]),
            _road_geometry("seg-adler-highway", [
                GeoPoint(lat=43.4850, lon=39.8950),
                GeoPoint(lat=43.4550, lon=39.9350),
            ]),
            _road_geometry("seg-polyana-gorge-no-data", [
                GeoPoint(lat=43.6250, lon=40.1450),
                GeoPoint(lat=43.6600, lon=40.2200),
            ]),
        )
        return [
            TrafficSegment(
                segmentId="seg-kurortny-center",
                geometry=kurortny_geometry,
                speedKph=19.0,
                sampledAt=sampled_at,
                expiresAt=expires_at,
                coverage=CoverageLevel.FULL,
            ),
            TrafficSegment(
                segmentId="seg-adler-highway",
                geometry=adler_geometry,
                speedKph=58.0,
                sampledAt=sampled_at,
                expiresAt=expires_at,
                coverage=CoverageLevel.FULL,
            ),
            TrafficSegment(
                segmentId="seg-polyana-gorge-no-data",
                geometry=polyana_geometry,
                speedKph=None,
                sampledAt=None,
                expiresAt=None,
                coverage=CoverageLevel.NONE,
            ),
        ]

    def get_road_events(self) -> list[RoadEvent]:
        now = datetime.now(timezone.utc)
        return [
            RoadEvent(
                id="evt-kurortny-works",
                type="roadworks",
                geometry=[GeoPoint(lat=43.5745, lon=39.7465)],
                severity=EventSeverity.MEDIUM,
                validFrom=now - timedelta(minutes=40),
                validTo=now + timedelta(hours=2),
                description="Дорожные работы на участке Курортного проспекта (сужение полосы)",
            ),
            RoadEvent(
                id="evt-adler-incident",
                type="accident",
                geometry=[GeoPoint(lat=43.4460, lon=39.9420)],
                severity=EventSeverity.HIGH,
                validFrom=now - timedelta(minutes=15),
                validTo=now + timedelta(hours=1),
                description="Оформление ДТП в районе подъезда к Адлеру",
            ),
        ]


store = NavigatorStateStore()


def search_sochi_places(query: str) -> list[PlaceItem]:
    return search_places(SOCHI_PLACES, query)


def search_places(places: list[PlaceItem], query: str) -> list[PlaceItem]:
    q = query.strip().lower()
    if not q:
        return places
    words = re.findall(r"\w+", q)
    if not words:
        return []
    results: list[PlaceItem] = []
    for place in places:
        haystack = f"{place.title} {place.subtitle or ''} {place.category or ''}".lower()
        tokens = re.findall(r"\w+", haystack)
        if all(word in tokens if word.isdigit() else word in haystack for word in words):
            results.append(place)
    return results


def reverse_sochi_place(lat: float, lon: float) -> PlaceItem:
    target = GeoPoint(lat=lat, lon=lon)
    nearest = min(SOCHI_PLACES, key=lambda item: _haversine_meters(target, item.location))
    dist_km = _haversine_meters(target, nearest.location) / 1000.0
    return PlaceItem(
        id="reverse-point",
        title=f"Рядом с «{nearest.title}» (~{dist_km:.1f} км)",
        subtitle=f"{lat:.4f}, {lon:.4f} • Сочи",
        location=target,
        category="coordinate",
    )


def build_sample_routes(start: GeoPoint, destination: GeoPoint) -> list[Route]:
    now = datetime.now(timezone.utc)
    distance_m = max(100.0, _haversine_meters(start, destination))
    duration_sec = max(60.0, distance_m / 12.0)
    mid = GeoPoint(
        lat=(start.lat + destination.lat) / 2,
        lon=(start.lon + destination.lon) / 2,
    )
    return [
        Route(
            id="route-sochi-main",
            geometry=[start, mid, destination],
            maneuvers=[
                Maneuver(
                    type="depart",
                    location=start,
                    instruction="Начните движение по маршруту в Сочи",
                    distanceToNextMeters=round(distance_m * 0.4, 1),
                ),
                Maneuver(
                    type="continue",
                    location=mid,
                    instruction="Продолжайте движение к точке назначения",
                    distanceToNextMeters=round(distance_m * 0.6, 1),
                ),
                Maneuver(
                    type="arrive",
                    location=destination,
                    instruction="Вы прибыли в точку назначения",
                    distanceToNextMeters=0.0,
                ),
            ],
            distanceMeters=round(distance_m, 1),
            durationSeconds=round(duration_sec, 1),
            eta=now + timedelta(seconds=duration_sec),
            trafficSampledAt=store.last_updated_at,
        )
    ]
