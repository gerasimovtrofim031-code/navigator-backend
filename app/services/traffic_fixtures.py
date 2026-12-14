from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from app.config import settings
from app.models.contract import LineString, LngLat, RoadClass, TrafficFeature, TrafficProperties


Bounds = tuple[float, float, float, float]


class Segment(NamedTuple):
    name: str
    coordinates: tuple[LngLat, ...]
    road_class: RoadClass
    congestion: int
    speed_kph: float | None
    free_flow_kph: float | None
    coverage: float


# Геометрия — отрезки контрольных маршрутов OSRM (© OpenStreetMap contributors).
# Скорость, затор и покрытие — синтетические.
SOCHI_SEGMENTS = (
    Segment("seaport", ((39.719278, 43.581403), (39.719930, 43.580612), (39.719971, 43.580533)), "service", 0, 19, 20, 1),
    Segment("sochi-poyarko", ((39.720124, 43.582707), (39.720283, 43.582780), (39.720809, 43.583033)), "residential", 1, 24, 30, 1),
    Segment("kurortny", ((39.720907, 43.583080), (39.721022, 43.582983), (39.722179, 43.582053)), "primary", 2, 25, 50, 0.75),
    Segment("sochi-gorkogo", ((39.722924, 43.583304), (39.723790, 43.584413), (39.723884, 43.584541)), "secondary", 3, 10, 40, 1),
    Segment("station", ((39.726694, 43.589208), (39.726733, 43.589407), (39.726812, 43.589782)), "secondary", 4, 0, 40, 1),
    Segment("sochi-station-access", ((39.727026, 43.590905), (39.727125, 43.590901), (39.727145, 43.590900)), "service", 0, None, None, 0),
)
MOSCOW_SEGMENTS = (
    Segment("moscow-tverskaya-zastava", ((37.582411, 55.776370), (37.582459, 55.776301), (37.582517, 55.776217)), "secondary", 0, 38, 40, 1),
    Segment("moscow-brestskaya", ((37.583315, 55.775256), (37.583446, 55.775151), (37.583752, 55.774959)), "secondary", 1, 30, 40, 1),
    Segment("moscow-sadovaya-kudrinskaya", ((37.590754, 55.766022), (37.590437, 55.765809), (37.590292, 55.765706)), "primary", 2, 24, 60, 0.75),
    Segment("moscow-novinsky", ((37.584368, 55.758386), (37.584320, 55.758186), (37.584304, 55.758120)), "primary", 3, 12, 60, 1),
    Segment("moscow-zubovsky", ((37.586045, 55.738575), (37.586120, 55.738508), (37.586187, 55.738467)), "primary", 4, 0, 60, 1),
    Segment("moscow-krymsky-val", ((37.600737, 55.733353), (37.603357, 55.732512), (37.603902, 55.732344)), "primary", 0, None, None, 0),
)

STARTED_AT = datetime.now(timezone.utc)


def enabled() -> bool:
    return settings.app_env == "dev" and settings.traffic_fixture_mode != "off"


def active_segments() -> tuple[Segment, ...]:
    return MOSCOW_SEGMENTS if settings.active_region == "moscow" else SOCHI_SEGMENTS


def window(now: datetime) -> tuple[datetime, datetime]:
    ttl = max(1, settings.traffic_ttl_seconds)
    if settings.traffic_fixture_mode == "stale":
        expires_at = min(STARTED_AT, now) - timedelta(seconds=1)
        return expires_at - timedelta(seconds=ttl), expires_at
    timestamp = int(now.timestamp())
    sampled_at = datetime.fromtimestamp(timestamp - timestamp % ttl, timezone.utc)
    return sampled_at, sampled_at + timedelta(seconds=ttl)


def coverage_for(segments: list[Segment] | tuple[Segment, ...]) -> float:
    return round(sum(segment.coverage for segment in segments) / len(segments), 2) if segments else 0.0


def visible_segments(bounds: Bounds) -> list[Segment]:
    return [
        segment for segment in active_segments()
        if any(intersects_box(a, b, bounds) for a, b in zip(segment.coordinates, segment.coordinates[1:]))
    ]


def intersects_box(a: LngLat, b: LngLat, bounds: Bounds) -> bool:
    west, south, east, north = bounds
    entry, exit = 0.0, 1.0
    for start, end, minimum, maximum in ((a[0], b[0], west, east), (a[1], b[1], south, north)):
        if start == end:
            if not minimum <= start <= maximum:
                return False
            continue
        crossings = sorted(((minimum - start) / (end - start), (maximum - start) / (end - start)))
        entry = max(entry, crossings[0])
        exit = min(exit, crossings[1])
    return entry <= exit


def to_feature(segment: Segment, zoom: int, sampled_at: datetime, expires_at: datetime) -> TrafficFeature:
    points = segment.coordinates if zoom > 10 else (segment.coordinates[0], segment.coordinates[-1])
    return TrafficFeature(
        id=f"fixture-{segment.name}",
        geometry=LineString(coordinates=list(points)),
        properties=TrafficProperties(
            congestion=segment.congestion,
            coverage=segment.coverage,
            speedKph=segment.speed_kph,
            freeFlowKph=segment.free_flow_kph,
            sampledAt=sampled_at if segment.coverage else None,
            expiresAt=expires_at if segment.coverage else None,
            roadClass=segment.road_class,
        ),
    )
