"""Короткая проверка одного экземпляра на localhost с реальным OSRM."""

from concurrent.futures import ThreadPoolExecutor
from math import ceil
from os import environ
from time import monotonic, sleep

import httpx


def main():
    port = int(environ.get("PORT", "18081"))
    with httpx.Client(base_url=f"http://127.0.0.1:{port}/v1/", trust_env=False,
                      headers={"X-Api-Key": environ["STAGING_TEST_KEY"]}, timeout=5) as client:
        payload = {"origin": {"type": "Point", "coordinates": [37.581701, 55.776371]},
                   "destination": {"type": "Point", "coordinates": [37.600241, 55.727094]}}
        route = client.post("routes", json=payload).raise_for_status().json()["routes"][0]
        progress = f"routes/{route['id']}/progress"
        requests = [
            ("POST", progress, {"lon": 37.582167, "lat": 55.776472}, "matched"),
            ("GET", "reverse?lon=37.6094&lat=55.7614", None, "address"),
            ("GET", "search?q=Тверская+13", None, "results"),
            ("POST", "routes", payload, "routes"),
        ]

        def measure(request):
            method, path, body, field = request
            start = monotonic()
            try:
                response = client.request(method, path, json=body)
                valid = response.status_code == 200 and bool(response.json().get(field))
            except (httpx.HTTPError, ValueError):
                valid = False
            return monotonic() - start, valid

        # 4 запроса/с, из них 1 построение каждые 4 с (лимит 30 в минуту).
        with ThreadPoolExecutor(max_workers=8) as pool:
            started = monotonic()
            futures = []
            for i in range(120):
                sleep(max(0, started + i / 4 - monotonic()))
                kind = i % 4
                if kind == 3 and i % 16 != 3:
                    kind = 0
                futures.append(pool.submit(measure, requests[kind]))
        results = [future.result() for future in futures]
        p95 = sorted(seconds for seconds, _ in results)[ceil(.95 * len(results)) - 1]
        errors = sum(not valid for _, valid in results) / len(results)
        print(f"{len(results)} запросов, p95={p95 * 1000:.1f} мс, ошибок {errors:.2%}")
        if p95 > .5 or errors >= .01:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
