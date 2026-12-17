"""Локальный индекс адресов, улиц и организаций Москвы."""

import re
import sqlite3
from contextlib import closing
from math import cos, radians
from pathlib import Path

from app.config import settings
from app.models.contract import Point, SearchResult


def normalize(text: str) -> list[str]:
    text = text.casefold().replace("ё", "е")
    text = re.sub(r"\b(?:дом|д)\.?\s*(?=\d)", "", text)
    text = re.sub(r"(?<=\d)\s*(?:корпус|корп|к)\.?\s*(?=\d)", "к", text)
    text = re.sub(r"(?<=\d)\s*(?:строение|стр|с)\.?\s*(?=\d)", "с", text)
    return re.findall(r"[^\W_]+", re.sub(r"\bул\b", "улица", text))


def database() -> Path | None:
    if (settings.app_env != "dev" or settings.simulate_traffic) and settings.active_region == "moscow" and settings.geocoder_db_path:
        return Path(settings.geocoder_db_path)
    return None


def connect(path: Path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def search(path, text, bounds, limit):
    tokens = normalize(re.sub(r"^(?:г\.?\s*)?москва[\s,]+", "", text, flags=re.I))
    if not tokens:
        return []
    query = " ".join(f'"{token}"' for token in tokens)
    if not tokens[-1][0].isdigit():
        query += "*"
    west, south, east, north = bounds
    with closing(connect(path)) as db:
        rows = db.execute("""
            SELECT id, title, address, lon, lat FROM names JOIN places ON places.rowid = names.rowid
            WHERE names MATCH ? AND lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?
            ORDER BY rank, id LIMIT ?
        """, (query, west, east, south, north, limit)).fetchall()
    return [SearchResult(id=uid, title=title, subtitle=address if address and address != title else "Москва",
                         point=Point(type="Point", coordinates=(lon, lat))) for uid, title, address, lon, lat in rows]


def reverse(path, point):
    scale = cos(radians(point.lat))
    radius = 80 / 111195
    with closing(connect(path)) as db:
        rows = db.execute("""
            SELECT address, lon, lat FROM places WHERE address IS NOT NULL
            AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?
        """, (point.lat - radius, point.lat + radius, point.lon - radius / scale, point.lon + radius / scale))
        distance, address = min(
            ((((lon - point.lon) * scale) ** 2 + (lat - point.lat) ** 2, label) for label, lon, lat in rows),
            default=(float("inf"), None),
        )
    return address if distance <= radius ** 2 else None
