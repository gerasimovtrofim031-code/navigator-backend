"""Слой долгосрочных работ из московской вырезки OSM, без имитации онлайн-событий."""

import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.models.contract import EventsResponse
from app.services.regional_catalog import MOSCOW
from app.services.snapshots import OSM_MAX_AGE


ROADS = {"motorway", "trunk", "primary", "secondary", "tertiary", "residential", "unclassified", "road"}
MSK = timezone(timedelta(hours=3))


def feature(uid, tags, coords, stamp):
    kind = tags.get("construction", "").removesuffix("_link")
    if tags.get("highway") != "construction" or kind not in ROADS:
        return None
    west, south, east, north = MOSCOW.bounds
    if len(coords) < 2 or not any(west <= x <= east and south <= y <= north for x, y in coords):
        return None
    end = stamp + OSM_MAX_AGE
    for field in ("opening_date", "end_date"):
        value = tags.get(field, "")
        if re.fullmatch(r"\d{4}(-\d\d){0,2}", value):
            try:
                date = datetime.fromisoformat(value + "-01" * (2 - value.count("-"))).replace(tzinfo=MSK)
            except ValueError:
                continue
            end = min(end, date)
    if end <= stamp:
        return None
    name = tags.get("name:ru") or tags.get("name") or "Участок дороги"
    return {
        "id": f"osm-work-{uid}",
        "geometry": {"type": "LineString", "coordinates": coords},
        "properties": {
            "type": "roadworks", "severity": 1, "validFrom": stamp, "validTo": end,
            "description": f"{name}. Строительство по карте OpenStreetMap от {stamp.astimezone(MSK):%d.%m.%Y}. "
                           "Оперативные сведения о проезде отсутствуют.",
        },
    }


def export(source, target):
    import osmium

    ways = osmium.FileProcessor(source).with_locations().with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
    latest = None
    candidates = []
    for way in ways:
        if latest is None or way.timestamp > latest:
            latest = way.timestamp
        if way.tags.get("highway") == "construction" and all(n.location.valid() for n in way.nodes):
            coords = [(round(n.lon, 6), round(n.lat, 6)) for n in way.nodes]
            candidates.append((way.id, dict(way.tags), coords))
    if latest is None or latest.year < 2000:
        raise ValueError("В выгрузке отсутствует время данных")
    features = [item for args in candidates if (item := feature(*args, latest))]
    data = EventsResponse(requestId="osm-roadworks", generatedAt=latest, features=features)
    with NamedTemporaryFile(dir=target.parent, delete=False) as output:
        temp = Path(output.name)
        try:
            output.write(data.model_dump_json(by_alias=True, exclude_none=True).encode())
            output.flush()
            temp.chmod(0o644)
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    print(f"© OpenStreetMap contributors, ODbL. Срез {latest}: {len(features)} участков")


if __name__ == "__main__":
    graph = Path(sys.argv[1])
    export(graph / "moscow.osm.pbf", graph / "roadworks.json")
