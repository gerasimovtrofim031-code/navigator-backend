import asyncio
import sqlite3
from collections import OrderedDict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from math import cos, hypot, radians
from time import monotonic, time
from uuid import uuid4

from app.config import settings
from app.models.contract import (
    LineString, LngLat, Maneuver, MatchedRoute, Route, RouteOptions, RouteProgressResponse,
)
from app.models.schemas import GeoPoint
from app.services.osrm_router import request_osrm_route


class RoutingUnavailable(Exception):
    pass


class UnsupportedRoutingOptions(Exception):
    pass


ROUTE_TTL_SECONDS = 25 * 60
MAX_STORED_ROUTES = 512
stored_routes: OrderedDict[str, tuple[float, Route]] = OrderedDict()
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


def to_route(raw: dict, options: RouteOptions, now: datetime) -> Route:
    steps = [step for leg in raw["legs"] for step in leg["steps"]]
    coordinates: list[LngLat] = []
    maneuvers: list[Maneuver] = []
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
            distanceToNextMeters=step["distance"],
            exitNumber=maneuver.get("exit"),
        ))

    return Route(
        id=uuid4().hex,
        geometry=LineString(coordinates=coordinates),
        distanceMeters=raw["distance"],
        durationSeconds=raw["duration"],
        etaAt=max(now, options.departure_at or now) + timedelta(seconds=raw["duration"]),
        coverage=0,
        maneuvers=maneuvers,
    )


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
        routes = []
    elif data["code"] == "Ok":
        routes = [to_route(raw, options, now) for raw in data["routes"][:3]]
    elif options.avoid_tolls and data["code"] in ("InvalidValue", "InvalidOptions"):
        raise UnsupportedRoutingOptions
    else:
        raise RoutingUnavailable
    last_success_at = now
    osrm_online = True
    if settings.route_db_path:
        await asyncio.to_thread(persist_routes, settings.route_db_path, routes)
        return routes
    expires_at = monotonic() + ROUTE_TTL_SECONDS
    prune_routes(monotonic())
    for route in routes:
        stored_routes[route.id] = (expires_at, route)
    while len(stored_routes) > MAX_STORED_ROUTES:
        stored_routes.popitem(last=False)
    return routes


def prune_routes(now: float) -> None:
    while stored_routes and next(iter(stored_routes.values()))[0] <= now:
        stored_routes.popitem(last=False)


def open_store(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=3)
    db.execute("CREATE TABLE IF NOT EXISTS routes (id TEXT PRIMARY KEY, expires REAL NOT NULL, payload TEXT NOT NULL)")
    db.execute("CREATE INDEX IF NOT EXISTS route_expiry ON routes(expires)")
    return db


def persist_routes(path: str, routes: list[Route]) -> None:
    now = time()
    with closing(open_store(path)) as db, db:
        db.execute("DELETE FROM routes WHERE expires <= ?", (now,))
        db.executemany("INSERT INTO routes VALUES (?, ?, ?)", [
            (route.id, now + ROUTE_TTL_SECONDS, route.model_dump_json(by_alias=True)) for route in routes
        ])


def get_route(route_id: str) -> Route | None:
    if settings.route_db_path:
        with closing(open_store(settings.route_db_path)) as db:
            row = db.execute("SELECT payload FROM routes WHERE id = ? AND expires > ?", (route_id, time())).fetchone()
        return Route.model_validate_json(row[0]) if row else None
    prune_routes(monotonic())
    cached = stored_routes.get(route_id)
    return cached[1] if cached else None


def match_progress(route: Route, position: GeoPoint, request_id: str) -> RouteProgressResponse:
    # Плоская проекция вокруг позиции достаточна для локального маршрута в Сочи.
    meters_per_lon = 111_195 * cos(radians(position.lat))
    projected = [
        ((lon - position.lon) * meters_per_lon, (lat - position.lat) * 111_195)
        for lon, lat in route.geometry.coordinates
    ]
    nearest_m = float("inf")
    best_distance = 0.0
    best_index = 0.0
    traveled = 0.0
    for index, ((ax, ay), (bx, by)) in enumerate(zip(projected, projected[1:])):
        dx, dy = bx - ax, by - ay
        length = hypot(dx, dy)
        fraction = min(1, max(0, -(ax * dx + ay * dy) / length**2)) if length else 0
        off_route = hypot(ax + fraction * dx, ay + fraction * dy)
        if off_route < nearest_m:
            nearest_m = off_route
            best_distance = traveled + fraction * length
            best_index = index + fraction
        traveled += length
    completed = best_distance / traveled if traveled else 1
    remaining_duration = route.duration_seconds * (1 - completed)
    next_maneuver = next(
        (index for index, step in enumerate(route.maneuvers) if step.shape_index > best_index),
        len(route.maneuvers) - 1,
    )
    return RouteProgressResponse(
        requestId=request_id,
        matched=MatchedRoute(distanceFromStartM=route.distance_meters * completed, offRouteM=nearest_m),
        remainingDistanceM=route.distance_meters * (1 - completed),
        remainingDurationSeconds=remaining_duration,
        etaAt=datetime.now(timezone.utc) + timedelta(seconds=remaining_duration),
        nextManeuverIndex=next_maneuver,
        coverage=0,
    )
