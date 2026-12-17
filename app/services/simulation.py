"""Локальные модели Москвы и Сочи. Скорости вычисляются по запросу."""

import json
from datetime import timedelta, timezone
from functools import lru_cache
from math import exp, hypot, sin
from typing import NamedTuple

from app.config import settings
from app.services.traffic_fixtures import Segment, intersects_box, window


class Road(NamedTuple):
    uid: str
    kind: str
    free: int
    points: tuple
    radial: float
    phase: float
    peak: str
    bounds: tuple


CENTRES = {"moscow": (37.6176, 55.752, 62.5), "sochi": (39.723, 43.586, 80.6)}


@lru_cache(maxsize=1)
def network(path, region):
    lon, lat, scale = CENTRES[region]

    def radius(point):
        return hypot((point[0] - lon) * scale, (point[1] - lat) * 111.2)

    roads, edges = [], {}
    with open(path) as stream:
        for line in stream:
            uid, kind, free, one_way, coords, peak = json.loads(line)
            points = tuple(map(tuple, coords))
            xs, ys = zip(*points)
            bounds = min(xs), min(ys), max(xs), max(ys)
            phase = (xs[0] * 84 + ys[0] * 137)
            length = hypot((xs[-1] - xs[0]) * scale, (ys[-1] - ys[0]) * 111.2)
            radial = (radius(points[-1]) - radius(points[0])) / max(.001, length)
            for reverse in range(1 if one_way else 2):
                road = Road(uid + ("-r" if reverse else "-f"), kind, free,
                            points[::-1] if reverse else points, -radial if reverse else radial,
                            phase, peak, bounds)
                roads.append(road)
                for edge in zip(road.points, road.points[1:]):
                    edges[edge] = road
    if not roads:
        raise ValueError("Пустая сеть имитации")
    if not any(radius(road.points[0]) < 50 for road in roads):
        raise ValueError("Сеть имитации не соответствует выбранному городу")
    return roads, edges


class Flow:
    def __init__(self, now):
        self.roads, self.edges = network(settings.simulation_network, settings.active_region)
        self.stamp, self.end = window(now)
        local = self.stamp.astimezone(timezone(timedelta(hours=3)))
        hour = {"morning": 9, "evening": 19}.get(settings.simulation_time, local.hour + local.minute / 60)
        day = local.weekday() if settings.simulation_time == "clock" else 3
        self.am = exp(-((hour - 9) / 1.65) ** 2) if day < 5 else 0
        self.pm = exp(-((hour - 19) / 1.9) ** 2) if day < 5 else 0
        self.day = (.23 if day < 5 else .31 if day == 5 else .16) * exp(-((hour - 14) / 5) ** 2)
        if settings.active_region == "sochi":
            # Курортное движение сохраняется в выходные, летом дневной пик сильнее.
            self.day = (.44 if day >= 5 else .33) * exp(-((hour - 14) / 5) ** 2)
            if local.month in (6, 7, 8, 9):
                self.day *= 1.4
        self.tick = self.stamp.timestamp() / 60

    def speed(self, road):
        am = self.am * (.53 - .27 * road.radial)
        pm = self.pm * (.61 + .24 * road.radial)
        wave = .72 + .31 * sin(road.phase + self.tick / 5) + .19 * sin(2 * road.phase - self.tick / 3)
        delay = (am + pm + self.day) * wave
        if road.peak == "coast":
            delay += .16 * (am + pm + self.day)
        # Исторический ориентир для наиболее загруженных радиальных трасс:
        # в пик около 5× свободного времени проезда, с локальными колебаниями.
        if road.peak == "am" and road.radial < -.5:
            delay = max(delay, self.am * (.80 + .08 * (wave - .72)))
        if road.peak == "pm" and road.radial > .5:
            delay = max(delay, self.pm * (.82 + .08 * (wave - .72)))
        return max(4, round(road.free * (1 - min(.92, delay)), 1))

    def get(self, edge):
        road = self.edges.get(edge)
        if road:
            return self.stamp, self.speed(road), 1.0

    def visible(self, bounds, zoom):
        west, south, east, north = bounds
        levels = {"motorway": 8, "trunk": 8, "primary": 11, "secondary": 12, "tertiary": 14}
        for road in self.roads:
            x, y, right, top = road.bounds
            if right < west or top < south or x > east or y > north or zoom < levels[road.kind]:
                continue
            if not any(intersects_box(a, b, bounds) for a, b in zip(road.points, road.points[1:])):
                continue
            speed = self.speed(road)
            level = sum(speed / road.free < threshold for threshold in (.85, .65, .45, .25))
            yield Segment("sim-" + road.uid, road.points, road.kind, level, speed, road.free, 1)
