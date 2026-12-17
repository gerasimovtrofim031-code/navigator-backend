"""Проверенные снимки дорожных данных. Поставщик заменяет файл атомарно."""

from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from app.config import settings
from app.models.contract import EventsResponse, Point, SourceStatus, TrafficResponse
from app.services.traffic_fixtures import intersects_box
from app.services.simulation import Flow

OSM_MAX_AGE = timedelta(days=7)


def visible(geometry, bounds):
    if isinstance(geometry, Point):
        return intersects_box(geometry.coordinates, geometry.coordinates, bounds)
    points = geometry.coordinates
    return any(intersects_box(a, b, bounds) for a, b in zip(points, points[1:]))


@lru_cache(maxsize=4)
def read(path, model, inode, modified):
    data = model.model_validate_json(path.read_bytes())
    for feature in data.features:
        geometry = feature.geometry
        coords = [geometry.coordinates] if isinstance(geometry, Point) else geometry.coordinates
        if not all(-180 <= x <= 180 and -90 <= y <= 90 for x, y in coords):
            raise ValueError("Неверные координаты")
        props = feature.properties
        if isinstance(data, EventsResponse):
            start, end = props.valid_from, props.valid_to
        else:
            start, end = props.sampled_at or data.sampled_at, props.expires_at or data.expires_at
        if start.tzinfo is None or (end and (end.tzinfo is None or end <= start)):
            raise ValueError("Неверный интервал измерения")
    return data


def load(kind, now):
    filename = settings.traffic_snapshot_path if kind == "traffic" else settings.events_snapshot_path
    return load_file(kind, filename, now)


def load_file(kind, filename, now):
    traffic = kind == "traffic"
    offline = SourceStatus(id="events" if kind == "osm" else kind, state="offline", coverageRatio=0, note="Нет доступного снимка")
    if not filename:
        return None, offline
    path = Path(filename)
    try:
        info = path.stat()
        data = read(path, TrafficResponse if traffic else EventsResponse, info.st_ino, info.st_mtime_ns)
        stamp = data.sampled_at if traffic else data.generated_at
        ttl = OSM_MAX_AGE if kind == "osm" else timedelta(seconds=settings.events_ttl_seconds)
        end = data.expires_at if traffic else stamp + ttl
        if stamp.tzinfo is None or end.tzinfo is None or stamp > now or end <= stamp:
            return None, offline
    except (OSError, ValueError, TypeError, OverflowError):
        return None, offline
    current = now < end
    status = SourceStatus(
        id="events" if kind == "osm" else kind, state="ok" if current else "stale", lastSuccessAt=stamp,
        freshnessSeconds=int((now - stamp).total_seconds()),
        coverageRatio=data.coverage if traffic and current else (0 if traffic else None),
    )
    return data if current else None, status


def measured(data, now):
    if not data or not data.coverage:
        return
    for feature in data.features:
        props = feature.properties
        if (props.sampled_at or data.sampled_at) <= now < (props.expires_at or data.expires_at):
            yield feature


def speeds(now):
    if settings.simulate_traffic:
        return Flow(now)
    data, _ = load("traffic", now)
    edges = {}
    for feature in measured(data, now):
        props = feature.properties
        if not props.coverage or props.speed_kph is None:
            continue
        coords = feature.geometry.coordinates
        for edge in zip(coords, coords[1:]):
            stamp = props.sampled_at or data.sampled_at
            if edge not in edges or stamp > edges[edge][0]:
                edges[edge] = (stamp, props.speed_kph, props.coverage)
    return edges
