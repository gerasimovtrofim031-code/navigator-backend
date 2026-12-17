"""Однократное обновление нормализованных снимков от поставщика."""

import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx

from app.config import settings
from app.services.snapshots import load_file


MAX_BYTES = 64 * 1024 * 1024


def download(client, kind, source, token, target):
    url = httpx.URL(source)
    if url.scheme != "https" or not url.host or url.userinfo:
        raise ValueError("Нужен адрес HTTPS без учётных данных")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    path = Path(target)
    with NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temp = Path(output.name)
        try:
            with client.stream("GET", url, headers=headers, follow_redirects=False) as response:
                response.raise_for_status()
                for chunk in response.iter_bytes(chunk_size=65536):
                    if output.tell() + len(chunk) > MAX_BYTES:
                        raise ValueError("Слишком большой снимок")
                    output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
            now = datetime.now(timezone.utc)
            data, status = load_file(kind, temp, now)
            if data is None:
                raise ValueError("Снимок не прошёл проверку")
            _, current = load_file(kind, path, now)
            if current.last_success_at and status.last_success_at < current.last_success_at:
                raise ValueError("Получен более старый снимок")
            temp.chmod(0o640)
            temp.replace(path)
            return len(data.features)
        finally:
            temp.unlink(missing_ok=True)


def main():
    configured = failed = False
    with httpx.Client(timeout=15) as client:
        for kind, target in (("traffic", settings.traffic_snapshot_path), ("events", settings.events_snapshot_path)):
            prefix = kind.upper()
            source = os.getenv(f"{prefix}_FEED_URL")
            if not source:
                continue
            configured = True
            try:
                if not target:
                    raise ValueError("Не задан файл назначения")
                count = download(client, kind, source, os.getenv(f"{prefix}_FEED_TOKEN"), target)
                print(f"{kind}: {count} объектов")
            except (OSError, ValueError, httpx.HTTPError, httpx.InvalidURL) as error:
                # Исключение может содержать адрес с ключом поставщика.
                logging.error("%s: обновление не удалось (%s)", kind, type(error).__name__)
                failed = True
    if not configured:
        raise SystemExit("Задайте TRAFFIC_FEED_URL или EVENTS_FEED_URL")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
