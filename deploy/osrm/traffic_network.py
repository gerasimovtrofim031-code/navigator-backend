"""Подготовка дорог для локальной имитации пробок из той же вырезки, что и OSRM."""

import json
import sys
from math import hypot
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.config import settings
from app.services.regional_catalog import MOSCOW
from app.services.simulation import CENTRES


FREE_FLOW = {"motorway": 95, "trunk": 75, "primary": 55, "secondary": 45, "tertiary": 35}
MORNING = {"шоссе Энтузиастов", "Волгоградский проспект", "Ярославское шоссе", "проспект Мира"}
EVENING = {"улица Новый Арбат", "Новый Арбат", "Кутузовский проспект", "Можайское шоссе"}
COAST = {"Курортный проспект", "улица Ленина", "Сухумское шоссе", "Новороссийское шоссе",
         "улица Горького", "улица Виноградная", "Виноградная улица", "улица Конституции СССР"}


def pieces(points, scale):
    start = 0
    length = 0
    for i, (a, b) in enumerate(zip(points, points[1:]), 1):
        length += hypot((b[0] - a[0]) * scale * 1000, (b[1] - a[1]) * 111195)
        if length >= 350 or i == len(points) - 1:
            if length > 0:
                yield points[start:i + 1]
            start, length = i, 0


def roads(way, region):
    tags = way.tags
    highway = tags.get("highway", "")
    kind = highway.removesuffix("_link")
    if kind not in FREE_FLOW or tags.get("area") == "yes":
        return
    if any(tags.get(key) in ("no", "private") for key in ("access", "motor_vehicle", "motorcar")):
        return
    if not all(n.location.valid() for n in way.nodes):
        return
    points = [(round(n.lon, 6), round(n.lat, 6)) for n in way.nodes]
    oneway = tags.get("oneway", "yes" if kind == "motorway" or tags.get("junction") == "roundabout" else "no")
    if oneway == "-1":
        points.reverse()
    speed = FREE_FLOW[kind]
    limit = tags.get("maxspeed", "")
    if limit.isdecimal() and 5 <= int(limit) <= 130:
        speed = min(speed, int(limit))
    if highway.endswith("_link"):
        speed = min(speed, 35)
    west, south, east, north = MOSCOW.bounds if region == "moscow" else settings.sochi_bounds
    name = tags.get("name:ru") or tags.get("name")
    peak = "am" if name in MORNING else "pm" if name in EVENING else ""
    if region == "sochi":
        peak = "coast" if name in COAST else ""
    for i, coords in enumerate(pieces(points, CENTRES[region][2])):
        if any(west <= x <= east and south <= y <= north for x, y in coords):
            yield [f"{way.id}-{i}", kind, speed, oneway in ("yes", "1", "true", "-1"), coords, peak]


def export(graph, region):
    import osmium

    ways = osmium.FileProcessor(graph / f"{region}.osm.pbf").with_locations().with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
    count = 0
    with NamedTemporaryFile(dir=graph, mode="w", delete=False) as output:
        temp = Path(output.name)
        try:
            for way in ways:
                for row in roads(way, region):
                    output.write(json.dumps(row, separators=(",", ":")) + "\n")
                    count += 1
            if not count:
                raise ValueError(f"Нет автомобильных дорог в границах региона {region}")
            output.flush()
            temp.replace(graph / "traffic-network.jsonl")
        finally:
            temp.unlink(missing_ok=True)
    print(f"© OpenStreetMap contributors, ODbL: {count} участков")


if __name__ == "__main__":
    export(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "moscow")
