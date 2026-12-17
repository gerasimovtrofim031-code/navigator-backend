import asyncio
import sqlite3
from collections import OrderedDict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from math import cos, hypot, radians, sin
from time import monotonic, time
from uuid import uuid4

from pydantic import BaseModel

from app.config import settings
from app.models.contract import (
    LineString, LngLat, Maneuver, MatchedRoute, Route, RouteOptions, RouteProgressResponse,
)
from app.models.schemas import GeoPoint
from app.services.osrm_router import request_osrm_route
from app.services import snapshots


class Trip(BaseModel):
    route: Route
    car: bool
    seconds: list[float]
    rating: int | None = None


class RoutingUnavailable(Exception):
    pass


class UnsupportedRoutingOptions(Exception):
    pass


ROUTE_TTL_SECONDS = 25 * 60
MAX_STORED_ROUTES = 512
stored_routes: OrderedDict[str, tuple[float, Trip]] = OrderedDict()
last_success_at: datetime | None = None
osrm_online: bool | None = None


DIRECTIONS = {
    "left": "turn_left",
    "right": "turn_right",
    "slight left": "turn_slight_left",
    "slight right": "turn_slight_right",
    "sharp left": "turn_sharp_left",
    "sharp right": "turn_sharp_right",
    "uturn": "uturn",
}
INSTRUCTIONS = {
    "depart": ("Начните движение", "Start moving"),
    "arrive": ("Вы прибыли в точку назначения", "You have arrived"),
    "turn_left": ("Поверните налево", "Turn left"),
    "turn_right": ("Поверните направо", "Turn right"),
    "turn_slight_left": ("Плавно поверните налево", "Bear left"),
    "turn_slight_right": ("Плавно поверните направо", "Bear right"),
    "turn_sharp_left": ("Резко поверните налево", "Make a sharp left"),
    "turn_sharp_right": ("Резко поверните направо", "Make a sharp right"),
    "straight": ("Продолжайте движение прямо", "Continue straight"),
    "roundabout_enter": ("Въезжайте на круговое движение", "Enter the roundabout"),
    "roundabout_exit": ("Съезжайте с кругового движения", "Exit the roundabout"),
    "merge": ("Влейтесь в поток", "Merge"),
    "fork_left": ("Держитесь левее на развилке", "Keep left at the fork"),
    "fork_right": ("Держитесь правее на развилке", "Keep right at the fork"),
    "ramp": ("Следуйте по съезду", "Take the ramp"),
    "uturn": ("Развернитесь", "Make a U-turn"),
}


def maneuver_type(kind: str, modifier: str | None, is_first: bool, is_last: bool) -> str:
    if is_first:
        return "depart"
    if is_last:
        return "arrive"
    if kind in ("roundabout", "rotary", "roundabout turn"):
        return "roundabout_enter"
    if kind in ("exit roundabout", "exit rotary"):
        return "roundabout_exit"
    if kind in ("on ramp", "off ramp"):
        return "ramp"
    if kind == "merge":
        return "merge"
    if kind == "fork" and modifier in ("left", "right", "slight left", "slight right"):
        return "fork_left" if modifier.endswith("left") else "fork_right"
    return DIRECTIONS.get(modifier, "straight")


def edge_length(a, b):
    return 111195 * hypot((b[0] - a[0]) * cos(radians(a[1])), b[1] - a[1])


def to_route(raw: dict, options: RouteOptions, now: datetime) -> Trip:
    steps = [step for leg in raw["legs"] for step in leg["steps"]]
    coordinates: list[LngLat] = []
    maneuvers: list[Maneuver] = []
    seconds = []
    for index, step in enumerate(steps):
        segment = [tuple(round(value, 6) for value in xy) for xy in step["geometry"]["coordinates"]]
        if not segment:
            raise ValueError("Пустая геометрия манёвра")
        shape_index = len(coordinates)
        if coordinates and coordinates[-1] == segment[0]:
            shape_index -= 1
        for point in segment:
            if not coordinates or coordinates[-1] != point:
                coordinates.append(point)
        start = len(seconds)
        lengths = [edge_length(a, b) for a, b in zip(coordinates[start:], coordinates[start + 1:])]
        length = sum(lengths)
        if length:
            seconds.extend(step.get("duration", step["distance"]) * part / length for part in lengths)

        maneuver = step["maneuver"]
        kind = maneuver_type(maneuver["type"], maneuver.get("modifier"), index == 0, index == len(steps) - 1)
        destination_step = kind == "arrive"
        if destination_step:
            shape_index = len(coordinates) - 1
        if maneuvers and shape_index <= maneuvers[-1].shape_index:
            if not destination_step:
                continue
            # Конец маршрута важнее промежуточного указания в той же точке.
            if len(maneuvers) == 1:
                coordinates.append(coordinates[-1])
                shape_index = len(coordinates) - 1
            else:
                maneuvers.pop()
        instructions = INSTRUCTIONS[kind]
        instruction = instructions[0 if options.lang == "ru" else 1]
        if maneuver.get("exit") and kind == "roundabout_enter":
            instruction += f", съезд {maneuver['exit']}" if options.lang == "ru" else f", exit {maneuver['exit']}"
        maneuvers.append(Maneuver(
            type=kind,
            shapeIndex=shape_index,
            instruction=instruction,
            roadName=(step.get("name") or "").strip() or None,
            distanceToNextMeters=step["distance"],
            exitNumber=maneuver.get("exit"),
        ))

    route = Route(
        id=uuid4().hex,
        geometry=LineString(coordinates=coordinates),
        distanceMeters=raw["distance"],
        durationSeconds=raw["duration"],
        etaAt=max(now, options.departure_at or now) + timedelta(seconds=raw["duration"]),
        coverage=0,
        maneuvers=maneuvers,
    )
    total = sum(seconds)
    if total:
        seconds = [s * route.duration_seconds / total for s in seconds]
    return Trip(route=route, seconds=seconds, car=options.travel_mode == "car")


def forecast(trip, start, speeds):
    """Пересчёт только непройденных рёбер; исходные времена OSRM неизменны."""
    points = trip.route.geometry.coordinates
    duration = covered = distance = 0.0
    stamp = None
    for i, (a, b, seconds) in enumerate(zip(points, points[1:], trip.seconds)):
        fraction = min(1.0, i + 1 - start)
        if fraction <= 0:
            continue
        length = edge_length(a, b)
        distance += fraction * length
        measurement = speeds.get((a, b))
        if measurement:
            sampled, speed, coverage = measurement
            # Для остановившегося потока ограничиваем прогноз скоростью 1 км/ч.
            seconds = seconds * (1 - coverage) + coverage * length * 3.6 / max(1, speed)
            covered += fraction * length * coverage
            stamp = min(stamp, sampled) if stamp else sampled
        duration += fraction * seconds
    return duration, min(1, covered / distance) if distance else 0, stamp


async def build_live_routes(points: list[GeoPoint], options: RouteOptions) -> list[Route]:
    global last_success_at, osrm_online
    base_url = {
        "car": settings.osrm_base_url,
        "walk": settings.osrm_walk_base_url,
        "bike": settings.osrm_bike_base_url,
    }[options.travel_mode]
    if not base_url:
        raise UnsupportedRoutingOptions
    params = {"overview": "false", "geometries": "geojson", "steps": "true", "alternatives": "true"}
    if options.avoid_tolls:
        params["exclude"] = "toll"
    data = await request_osrm_route(base_url, points, params)
    now = datetime.now(timezone.utc)
    if data["code"] in ("NoRoute", "NoSegment"):
        trips = []
    elif data["code"] == "Ok":
        trips = [to_route(raw, options, now) for raw in data["routes"][:3]]
    elif options.avoid_tolls and data["code"] in ("InvalidValue", "InvalidOptions"):
        raise UnsupportedRoutingOptions
    else:
        raise RoutingUnavailable
    last_success_at = now
    osrm_online = True
    if settings.route_db_path:
        await asyncio.to_thread(persist_routes, settings.route_db_path, trips)
    else:
        remember(trips)
    speeds = await asyncio.to_thread(snapshots.speeds, now) if trips and trips[0].car else {}
    routes = []
    for trip in trips:
        duration, coverage, stamp = forecast(trip, 0, speeds)
        route = trip.route
        if stamp:
            route = route.model_copy(update={
                "duration_seconds": duration, "eta_at": route.eta_at + timedelta(seconds=duration - route.duration_seconds),
                "traffic_sampled_at": stamp, "coverage": coverage,
                "tag": "Тест пробок" if settings.simulate_traffic else route.tag,
            })
        routes.append(route)
    if options.avoid_traffic and any(route.traffic_sampled_at for route in routes):
        routes.sort(key=lambda route: route.duration_seconds)
    return routes


def remember(trips):
    expires_at = monotonic() + ROUTE_TTL_SECONDS
    prune_routes(monotonic())
    for trip in trips:
        stored_routes[trip.route.id] = (expires_at, trip)
    while len(stored_routes) > MAX_STORED_ROUTES:
        stored_routes.popitem(last=False)


def prune_routes(now: float) -> None:
    while stored_routes and next(iter(stored_routes.values()))[0] <= now:
        stored_routes.popitem(last=False)


def open_store(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=3)
    db.execute("CREATE TABLE IF NOT EXISTS routes (id TEXT PRIMARY KEY, expires REAL NOT NULL, payload TEXT NOT NULL)")
    db.execute("CREATE INDEX IF NOT EXISTS route_expiry ON routes(expires)")
    return db


def persist_routes(path: str, trips: list[Trip]) -> None:
    now = time()
    with closing(open_store(path)) as db, db:
        db.execute("DELETE FROM routes WHERE expires <= ?", (now,))
        db.executemany("INSERT INTO routes VALUES (?, ?, ?)", [
            (trip.route.id, now + ROUTE_TTL_SECONDS, trip.model_dump_json(by_alias=True)) for trip in trips
        ])


def get_route(route_id: str) -> Trip | None:
    if settings.route_db_path:
        now = time()
        with closing(open_store(settings.route_db_path)) as db, db:
            row = db.execute(
                "UPDATE routes SET expires = max(expires, ?) WHERE id = ? AND expires > ? RETURNING payload",
                (now + ROUTE_TTL_SECONDS, route_id, now),
            ).fetchone()
        return Trip.model_validate_json(row[0]) if row else None
    now = monotonic()
    prune_routes(now)
    cached = stored_routes.get(route_id)
    if cached:
        stored_routes[route_id] = (now + ROUTE_TTL_SECONDS, cached[1])
        stored_routes.move_to_end(route_id)
    return cached[1] if cached else None


def rate_trip(route_id: str, stars: int) -> int | None:
    if not settings.route_db_path:
        cached = stored_routes.get(route_id)
        if not cached or cached[0] <= monotonic():
            return None
        trip = cached[1]
        trip.rating = trip.rating or stars
        return trip.rating
    # Для повторной отправки достаточно отпечатка случайного идентификатора, без геометрии.
    digest = sha256(route_id.encode()).digest()
    with closing(open_store(settings.route_db_path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS ratings (digest BLOB PRIMARY KEY, stars INTEGER NOT NULL)")
        db.execute(
            "INSERT OR IGNORE INTO ratings SELECT ?, ? FROM routes WHERE id = ? AND expires > ?",
            (digest, stars, route_id, time()),
        )
        row = db.execute("SELECT stars FROM ratings WHERE digest = ?", (digest,)).fetchone()
        return row[0] if row else None


def match_progress(trip: Trip, position: GeoPoint, request_id: str) -> RouteProgressResponse:
    route = trip.route
    meters_per_lon = 111_195 * cos(radians(position.lat))
    projected = [
        ((lon - position.lon) * meters_per_lon, (lat - position.lat) * 111_195)
        for lon, lat in route.geometry.coordinates
    ]
    nearest_m = best_score = float("inf")
    heading = getattr(position, "heading", None)
    speed = getattr(position, "speed_kph", None)
    course = radians(heading) if heading is not None and (speed is None or speed >= 5) else None
    best_distance = 0.0
    best_index = 0.0
    traveled = 0.0
    for index, ((ax, ay), (bx, by)) in enumerate(zip(projected, projected[1:])):
        dx, dy = bx - ax, by - ay
        length = hypot(dx, dy)
        fraction = min(1, max(0, -(ax * dx + ay * dy) / length**2)) if length else 0
        off_route = hypot(ax + fraction * dx, ay + fraction * dy)
        # На дублёрах и пересечениях учитываем курс, сохраняя реальное расстояние до дороги.
        score = off_route
        if course is not None and length:
            score += 6 * (1 - (dx * sin(course) + dy * cos(course)) / length)
        if score + 1e-6 < best_score:
            best_score = score
            nearest_m = off_route
            best_distance = traveled + fraction * length
            best_index = index + fraction
        traveled += length
    completed = best_distance / traveled if traveled else 1
    now = datetime.now(timezone.utc)
    remaining_duration, coverage, stamp = forecast(trip, best_index, snapshots.speeds(now) if trip.car else {})
    next_maneuver = next(
        (index for index, step in enumerate(route.maneuvers) if step.shape_index > best_index),
        len(route.maneuvers) - 1,
    )
    return RouteProgressResponse(
        requestId=request_id,
        matched=MatchedRoute(distanceFromStartM=route.distance_meters * completed, offRouteM=nearest_m),
        remainingDistanceM=route.distance_meters * (1 - completed),
        remainingDurationSeconds=remaining_duration,
        etaAt=now + timedelta(seconds=remaining_duration),
        nextManeuverIndex=next_maneuver,
        trafficSampledAt=stamp,
        coverage=coverage,
    )
