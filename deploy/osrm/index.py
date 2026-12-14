"""Сборка индекса из вырезки графа: python3 -m deploy.osrm.index <каталог>."""

import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from app.services.geocoder import normalize
from app.services.regional_catalog import MOSCOW


def place(feature):
    tags = feature["properties"]
    street, number = tags.get("addr:street"), tags.get("addr:housenumber")
    address = f"{street}, {number}" if street and number else None
    name = tags.get("name:ru") or tags.get("name")
    if not address and not (name and any(k in tags for k in (
        "amenity", "shop", "tourism", "leisure", "office", "railway", "highway", "public_transport", "historic",
    ))):
        return None
    geometry = feature["geometry"]
    coords = geometry["coordinates"]
    if geometry["type"] == "Point":
        lon, lat = coords
    elif geometry["type"] == "LineString":
        lon, lat = coords[len(coords) // 2]
    elif geometry["type"] in ("MultiPolygon", "Polygon"):
        ring = coords[0][0] if geometry["type"] == "MultiPolygon" else coords[0]
        lon, lat = (sum(axis) / (len(ring) - 1) for axis in zip(*ring[:-1]))
    else:
        return None
    west, south, east, north = MOSCOW.bounds
    if not (west <= lon <= east and south <= lat <= north):
        return None
    return feature["id"], name or address, address, round(lon, 6), round(lat, 6)


def build(db, features):
    db.executescript("""
        CREATE TABLE places(id TEXT UNIQUE, title TEXT, address TEXT, lon REAL, lat REAL);
        CREATE VIRTUAL TABLE names USING fts5(words);
    """)
    streets = set()
    for feature in features:
        row = place(feature)
        if row is None:
            continue
        _, title, address, _, _ = row
        if not address and "highway" in feature["properties"]:
            if title in streets:
                continue
            streets.add(title)
        words = normalize(title)
        if address and title != address:
            words.extend(normalize(address))
        cursor = db.execute("INSERT INTO places VALUES (?,?,?,?,?)", row)
        db.execute("INSERT INTO names(rowid, words) VALUES (?,?)", (cursor.lastrowid, " ".join(words)))
    db.execute("CREATE INDEX nearby ON places(lat,lon) WHERE address IS NOT NULL")
    count = db.execute("SELECT count(*) FROM places").fetchone()[0]
    if not count:
        raise ValueError("В индексе нет объектов Москвы")
    return count


def main(directory):
    temporary = directory / "places.tmp"
    temporary.unlink(missing_ok=True)
    command = ["osmium", "export", str(directory / "moscow.osm.pbf"), "-u", "type_id", "-f", "geojsonseq"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process, closing(sqlite3.connect(temporary)) as db, db:
        count = build(db, (json.loads(line.lstrip(b"\x1e")) for line in process.stdout))
        if process.wait():
            raise RuntimeError("Ошибка выгрузки OSM")
    temporary.replace(directory / "places.sqlite3")
    print(f"В индекс добавлено объектов: {count}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
