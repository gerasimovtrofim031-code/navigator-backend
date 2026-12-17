import unittest
import sqlite3
from contextlib import closing
import json
from datetime import datetime, timedelta, timezone
from os import environ
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

from app.main import app
from app.feed_sync import download
from app.config import Settings, settings
from app.models.schemas import GeoPoint
from app.services import sochi_seed
from app.services.contract_http import buckets
from app.services.live_routes import stored_routes
from deploy.osrm.index import build
from deploy.osrm.roadworks import feature
from app.models.contract import EventsResponse


PORT = {"type": "Point", "coordinates": [39.718641, 43.581127]}
STATION = {"type": "Point", "coordinates": [39.728483, 43.591286]}
REQUEST = {"origin": PORT, "destination": STATION}
BOUNDS = "39.55,43.35,40.35,43.85"
MOSCOW_BOUNDS = "37.55,55.72,37.63,55.79"


def osrm_step(kind, coordinates, distance, modifier=None):
    return {
        "maneuver": {"type": kind, "modifier": modifier},
        "geometry": {"type": "LineString", "coordinates": coordinates},
        "distance": distance,
    }


TURN = [39.725, 43.584]
OSRM_ROUTE = {
    "code": "Ok",
    "routes": [{
        "legs": [{"steps": [
            osrm_step("depart", [PORT["coordinates"], TURN], 800),
            osrm_step("turn", [TURN, STATION["coordinates"]], 1000, "left"),
            osrm_step("arrive", [STATION["coordinates"]] * 2, 0),
        ]}],
        "distance": 1800,
        "duration": 300,
    }],
}


class ContractTest(unittest.TestCase):
    def setUp(self):
        regional_settings = patch.multiple(settings, app_env="dev", navigator_test_region="sochi", traffic_fixture_mode="off")
        regional_settings.start()
        self.addCleanup(regional_settings.stop)
        self.addCleanup(buckets.clear)
        self.addCleanup(stored_routes.clear)
        keys = patch("app.main.api_keys", {"test-key"})
        keys.start()
        self.addCleanup(keys.stop)
        self.client = TestClient(app, headers={"X-Api-Key": "test-key", "X-Request-Id": "test-request"})
        self.addCleanup(self.client.close)

    def test_health_and_authentication(self):
        with TestClient(app) as anonymous:
            health = anonymous.get("/v1/health")
            self.assertEqual(200, health.status_code)
            self.assertEqual({"routes", "traffic", "events", "geocoder"}, {source["id"] for source in health.json()["sources"]})
            unauthorized = anonymous.get("/v1/search", params={"q": "Сочи"})
            self.assertEqual(401, unauthorized.status_code)
            self.assertEqual("unauthorized", unauthorized.json()["error"]["type"])
            self.assertEqual(unauthorized.headers["X-Request-Id"], unauthorized.json()["requestId"])

    def test_search_returns_geojson_and_respects_bounds(self):
        result = self.client.get("/v1/search", params={"q": "Сочи", "limit": 1}).json()
        self.assertEqual("test-request", result["requestId"])
        self.assertEqual(1, len(result["results"]))
        self.assertEqual(STATION, result["results"][0]["point"])
        for params in ({"q": "  "}, {"q": "Сочи", "bbox": "0,0,1,1"}):
            self.assertEqual([], self.client.get("/v1/search", params=params).json()["results"])

    def test_sochi_centre_search(self):
        for query, expected in (
            ("Театральная, 2", "sochi-winter-theatre"),
            ("Курортный проспект, 51", "sochi-art-museum"),
            ("Навагинская", "sochi-navaginskaya"),
            ("Приморская набережная", "sochi-promenade"),
        ):
            with self.subTest(query=query):
                results = self.client.get("/v1/search", params={"q": query}).json()["results"]
                self.assertEqual(expected, results[0]["id"])
        for query in ("Курортный, 5", ",,"):
            self.assertEqual([], self.client.get("/v1/search", params={"q": query}).json()["results"])

    def test_reverse_labels_known_place(self):
        lon, lat = PORT["coordinates"]
        response = self.client.get("/v1/reverse", params={"lon": lon, "lat": lat})
        self.assertEqual(200, response.status_code)
        self.assertEqual(PORT, response.json()["point"])
        self.assertIn("Войкова", response.json()["address"]["formatted"])

    def test_default_region_and_moscow_only_in_dev(self):
        with patch.dict(environ, {}, clear=True):
            self.assertEqual("sochi", Settings(_env_file=None).active_region)
        with patch.dict(environ, {"APP_ENV": "dev", "NAVIGATOR_TEST_REGION": "moscow"}, clear=True):
            self.assertEqual("moscow", Settings(_env_file=None).active_region)
        with patch.multiple(settings, app_env="staging", navigator_test_region="moscow", traffic_fixture_mode="fresh"):
            self.assertEqual([], self.client.get("/v1/search", params={"q": "Белорусский вокзал"}).json()["results"])
            self.assertEqual([], self.client.get("/v1/search", params={"q": "Зимний театр"}).json()["results"])
            sochi = self.client.get("/v1/search", params={"q": "вокзал сочи"}).json()["results"]
            self.assertEqual("sochi-station", sochi[0]["id"])
            response = self.client.get("/v1/traffic", params={"bbox": MOSCOW_BOUNDS, "zoom": 15})
            self.assertNotIn("X-Navigator-Traffic-Source", response.headers)
            self.assertEqual([], response.json()["features"])

    def test_moscow_staging_has_moscow_bounds_without_dev_data(self):
        with patch.multiple(settings, app_env="staging-moscow", navigator_test_region="sochi", traffic_fixture_mode="fresh"):
            health = self.client.get("/v1/health").json()
            sources = {source["id"]: source["state"] for source in health["sources"]}
            self.assertEqual("offline", sources["geocoder"])
            self.assertEqual("offline", sources["traffic"])
            for query in ("Белорусский вокзал", "вокзал сочи"):
                self.assertEqual([], self.client.get("/v1/search", params={"q": query}).json()["results"])
            point = self.client.get("/v1/reverse?lon=37.581701&lat=55.776371").json()
            self.assertEqual("Москва", point["address"]["city"])
            self.assertNotIn("Белорусский", point["address"]["formatted"])
            self.assertEqual(422, self.client.get("/v1/reverse?lon=39.72&lat=43.58").status_code)

    def test_production_region_ignores_dev_switches(self):
        with patch.multiple(settings, app_env="production", navigator_region=None, navigator_test_region="sochi",
                            traffic_fixture_mode="fresh", geocoder_db_path=None):
            self.assertEqual("moscow", settings.active_region)
            self.assertEqual([], self.client.get("/v1/search?q=Сочи").json()["results"])
            self.assertEqual([], self.client.get(f"/v1/traffic?bbox={MOSCOW_BOUNDS}&zoom=15").json()["features"])
            with patch.object(settings, "navigator_region", "sochi"):
                self.assertEqual("sochi", settings.active_region)

    def test_moscow_address_index(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "places.sqlite3"
            with closing(sqlite3.connect(path)) as db, db:
                build(db, [
                    {"id": f"n{i}", "geometry": {"type": "Point", "coordinates": [37.61 + i * .01, 55.75]},
                     "properties": {"addr:street": "Тестовая улица", "addr:housenumber": number,
                                    "name": "Кофейня Ёжик", "amenity": "cafe"}}
                    for i, number in enumerate(("15 к2", "15 к20"))
                ])
            with patch.multiple(settings, app_env="production", geocoder_db_path=str(path)):
                def search(q, **params):
                    return self.client.get("/v1/search", params={"q": q, **params}).json()["results"]

                result = search("Москва, Тестовая ул., д. 15 корпус 2")
                self.assertEqual(["n0"], [entry["id"] for entry in result])
                self.assertEqual(1, len(search("кофейня еж", limit=1)))
                self.assertEqual([], search("ежик", bbox="37,55,37.5,55.5"))
                self.assertEqual([], search("несуществующее"))
                address = self.client.get("/v1/reverse?lon=37.6101&lat=55.75").json()["address"]
                self.assertEqual("Тестовая улица, 15 к2", address["formatted"])
                unknown = self.client.get("/v1/reverse?lon=37.7&lat=55.75").json()["address"]
                self.assertEqual("55.750000, 37.700000", unknown["formatted"])

    def test_moscow_search_reverse_and_route_bounds(self):
        with patch.object(settings, "navigator_test_region", "moscow"):
            origin, destination = [
                self.client.get("/v1/search", params={"q": title}).json()["results"][0]
                for title in ("Белорусский вокзал", "Парк Горького")
            ]
            self.assertEqual("moscow-belorussky-station", origin["id"])
            self.assertEqual("moscow-gorky-park", destination["id"])
            self.assertEqual([], self.client.get(
                "/v1/search", params={"q": "Белорусский вокзал", "bbox": BOUNDS},
            ).json()["results"])
            self.assertEqual([], self.client.get("/v1/search", params={"q": "Морской порт Сочи"}).json()["results"])
            lon, lat = origin["point"]["coordinates"]
            address = self.client.get("/v1/reverse", params={"lon": lon, "lat": lat}).json()["address"]
            self.assertEqual("Москва", address["city"])
            self.assertIn("Тверская Застава", address["formatted"])
            lon, lat = PORT["coordinates"]
            self.assertEqual(422, self.client.get("/v1/reverse", params={"lon": lon, "lat": lat}).status_code)
            with patch("app.services.live_routes.request_osrm_route", return_value={"code": "NoRoute"}) as osrm:
                response = self.client.post("/v1/routes", json={
                    "origin": origin["point"], "destination": destination["point"], "waypoints": [PORT],
                })
                self.assertEqual(200, response.status_code)
                self.assertEqual([], response.json()["routes"])
                self.assertIn("Москва", response.json()["noRouteReason"])
                osrm.assert_not_called()
                response = self.client.post("/v1/routes", json={
                    "origin": origin["point"], "destination": destination["point"],
                })
                self.assertEqual(200, response.status_code)
                osrm.assert_called_once()

    def test_route_and_progress(self):
        with patch("app.services.live_routes.request_osrm_route", return_value=OSRM_ROUTE):
            response = self.client.post("/v1/routes", json=REQUEST)
        self.assertEqual(200, response.status_code)
        route = response.json()["routes"][0]
        self.assertEqual([PORT["coordinates"], TURN, STATION["coordinates"]], route["geometry"]["coordinates"])
        self.assertEqual([0, 1, 2], [maneuver["shapeIndex"] for maneuver in route["maneuvers"]])
        self.assertEqual("turn_left", route["maneuvers"][1]["type"])

        endpoint = f"/v1/routes/{route['id']}/progress"
        progress = self.client.post(endpoint, json={"lon": TURN[0], "lat": TURN[1]}).json()
        self.assertAlmostEqual(0, progress["matched"]["offRouteM"])
        self.assertEqual(2, progress["nextManeuverIndex"])
        self.assertLess(progress["remainingDistanceM"], route["distanceMeters"])
        with patch("app.services.live_routes.monotonic", return_value=float("inf")):
            self.assertEqual(404, self.client.post(endpoint, json={"lon": TURN[0], "lat": TURN[1]}).status_code)

    def test_progress_survives_process_replacement_until_ttl(self):
        with TemporaryDirectory() as directory:
            path = str(Path(directory) / "routes.sqlite3")
            with patch.object(settings, "route_db_path", path):
                with patch("app.services.live_routes.request_osrm_route", return_value=OSRM_ROUTE):
                    route = self.client.post("/v1/routes", json=REQUEST).json()["routes"][0]
                endpoint = f"/v1/routes/{route['id']}/progress"
                code = (
                    "from fastapi.testclient import TestClient\n"
                    "from app.main import app\n"
                    f"r = TestClient(app).post('{endpoint}', headers={{'X-Api-Key':'temporary'}}, "
                    "json={'lon':39.725,'lat':43.584})\n"
                    "print(r.status_code, r.json()['nextManeuverIndex'])"
                )
                result = subprocess.run(
                    [sys.executable, "-c", code], cwd=Path(__file__).parent,
                    env={**environ, "ROUTE_DB_PATH": path, "NAVIGATOR_API_KEYS": "temporary"},
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual("200 2", result.stdout.strip(), result.stderr)
                with patch("app.services.live_routes.time", return_value=1e12):
                    expired = self.client.post(endpoint, json={"lon": TURN[0], "lat": TURN[1]})
                    self.assertEqual(404, expired.status_code)
                    self.assertEqual("not_found", expired.json()["error"]["type"])

    def test_trip_rating_is_validated_and_idempotent(self):
        with TemporaryDirectory() as directory, patch.object(settings, "route_db_path", str(Path(directory) / "routes.db")), \
                patch("app.services.live_routes.request_osrm_route", return_value=OSRM_ROUTE):
            route = self.client.post("/v1/routes", json=REQUEST).json()["routes"][0]
            url = f"/v1/routes/{route['id']}/rating"
            self.assertEqual(422, self.client.post(url, json={"stars": 6}).status_code)
            self.assertEqual(4, self.client.post(url, json={"stars": 4}).json()["stars"])
            self.assertEqual(4, self.client.post(url, json={"stars": 2}).json()["stars"])
            self.assertEqual(429, self.client.post("/v1/routes/unknown/rating", json={"stars": 1}).status_code)
            buckets.clear()
            self.assertEqual(404, self.client.post("/v1/routes/unknown/rating", json={"stars": 1}).status_code)

    def test_progress_extends_only_active_route(self):
        with TemporaryDirectory() as directory, patch("app.services.live_routes.request_osrm_route", return_value=OSRM_ROUTE):
            for path in (None, str(Path(directory) / "routes.sqlite3")):
                with patch.object(settings, "route_db_path", path), patch("app.services.live_routes.time") as wall, \
                        patch("app.services.live_routes.monotonic") as mono:
                    wall.return_value = mono.return_value = 100
                    route = self.client.post("/v1/routes", json=REQUEST).json()["routes"][0]
                    for minute, status in [(24, 200), (48, 200), (74, 404)]:
                        wall.return_value = mono.return_value = 100 + minute * 60
                        result = self.client.post(f"/v1/routes/{route['id']}/progress", json={"lon": TURN[0], "lat": TURN[1]})
                        self.assertEqual(status, result.status_code)

    def test_heading_disambiguates_return_leg_when_moving(self):
        start = PORT["coordinates"]
        end = [start[0] + .01, start[1]]
        steps = [osrm_step("depart", [start, end, start], 1600), osrm_step("arrive", [start, start], 0)]
        raw = {"code": "Ok", "routes": [{"legs": [{"steps": steps}], "distance": 1600, "duration": 200}]}
        with patch("app.services.live_routes.request_osrm_route", return_value=raw):
            route = self.client.post("/v1/routes", json=REQUEST).json()["routes"][0]
        for heading, speed, expected in [(90, 30, 400), (270, 30, 1200), (270, 0, 400)]:
            fix = dict(lon=start[0] + .005, lat=start[1], heading=heading, speedKph=speed)
            result = self.client.post(f"/v1/routes/{route['id']}/progress", json=fix).json()
            self.assertAlmostEqual(expected, result["matched"]["distanceFromStartM"], delta=1)

    def test_no_route_and_outage_are_distinct(self):
        with patch("app.services.live_routes.request_osrm_route", return_value={"code": "NoRoute"}):
            no_route = self.client.post("/v1/routes", json=REQUEST)
        self.assertEqual(200, no_route.status_code)
        self.assertEqual([], no_route.json()["routes"])
        self.assertTrue(no_route.json()["noRouteReason"])

        with patch("app.services.live_routes.request_osrm_route", side_effect=httpx.ConnectError("offline")):
            outage = self.client.post("/v1/routes", json=REQUEST)
        self.assertEqual(503, outage.status_code)
        self.assertEqual("upstream_unavailable", outage.json()["error"]["type"])
        self.assertTrue(outage.json()["error"]["retryable"])

    def test_no_synthetic_traffic_or_events(self):
        with patch.object(settings, "traffic_fixture_mode", "off"):
            traffic = self.client.get("/v1/traffic", params={"bbox": BOUNDS, "zoom": 15}).json()
        self.assertEqual(("FeatureCollection", 0, []), (traffic["type"], traffic["coverage"], traffic["features"]))
        events = self.client.get("/v1/events", params={"bbox": BOUNDS}).json()
        self.assertEqual(("FeatureCollection", []), (events["type"], events["features"]))

    def test_routing_logs_have_categories_without_route_or_coordinates(self):
        with self.assertLogs("app.routers.v1", level="WARNING") as capture:
            for failure in (httpx.ReadTimeout("39.718641"), httpx.ConnectError("39.718641")):
                with patch("app.services.live_routes.request_osrm_route", side_effect=failure):
                    self.client.post("/v1/routes", json=REQUEST)
            with patch("app.services.live_routes.request_osrm_route", return_value={"code": "NoRoute"}):
                self.client.post("/v1/routes", json=REQUEST)
            self.client.post("/v1/routes/private-id/progress", json={"lon": 39.718641, "lat": 43.58})
        messages = "\n".join(capture.output)
        for outcome in ("timeout", "provider_error", "no_route", "expired_or_unknown"):
            self.assertIn("outcome=" + outcome, messages)
        self.assertNotIn("39.718641", messages)
        self.assertNotIn("private-id", messages)

    def test_sochi_simulation_map_route_progress_and_season(self):
        from app.services.simulation import Flow

        coords = [PORT["coordinates"], TURN, STATION["coordinates"]]
        edge = tuple(map(tuple, coords[:2]))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "traffic-network.jsonl"
            path.write_text(json.dumps(["1", "primary", 50, False, coords, "coast"]))
            with patch.multiple(settings, simulation_network=str(path), traffic_snapshot_path=None,
                                simulation_time="clock"):
                winter = datetime(2026, 1, 4, 11, tzinfo=timezone.utc)
                summer = datetime(2026, 7, 5, 11, tzinfo=timezone.utc)
                self.assertLess(Flow(summer).get(edge)[1], Flow(winter).get(edge)[1])
                with patch.object(settings, "navigator_test_region", "moscow"):
                    with self.assertRaises(ValueError):
                        Flow(winter)
                settings.simulation_time = "evening"
                with patch("app.services.live_routes.request_osrm_route", return_value=OSRM_ROUTE):
                    route = self.client.post("/v1/routes", json=REQUEST).json()["routes"][0]
                self.assertEqual("Тест пробок", route["tag"])
                self.assertAlmostEqual(1, route["coverage"])
                progress = self.client.post(f"/v1/routes/{route['id']}/progress",
                                            json=dict(zip(("lon", "lat"), coords[0]))).json()
                self.assertAlmostEqual(1, progress["coverage"])
                if route["trafficSampledAt"] == progress["trafficSampledAt"]:
                    self.assertAlmostEqual(route["durationSeconds"], progress["remainingDurationSeconds"])
                result = self.client.get(f"/v1/traffic?bbox={BOUNDS}&zoom=15").json()
                self.assertEqual(2, len(result["features"]))
                self.assertEqual([], self.client.get(f"/v1/traffic?bbox={MOSCOW_BOUNDS}&zoom=15").json()["features"])
                self.assertIn("Сочи", self.client.get("/v1/health").json()["sources"][1]["note"])

    def test_moscow_simulation_direction_time_and_isolation(self):
        from app.services import snapshots

        a, b = (37.56, 55.752), (37.57, 55.752)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "roads.jsonl"
            path.write_text(json.dumps(["1", "primary", 50, False, [a, b], "am"]) + "\n" +
                            json.dumps(["2", "secondary", 40, True, [b, [37.58, 55.752]], ""]))
            with patch.multiple(settings, navigator_test_region="moscow", simulation_network=str(path),
                                traffic_snapshot_path=None, simulation_time="clock"):
                morning = datetime(2026, 12, 17, 6, tzinfo=timezone.utc)
                am = snapshots.speeds(morning)
                pm = snapshots.speeds(morning + timedelta(hours=10))
                self.assertLess(am.get((a, b))[1], am.get((b, a))[1])
                self.assertGreater(pm.get((a, b))[1], pm.get((b, a))[1])
                self.assertIsNone(am.get(((37.58, 55.752), b)))
                self.assertGreater(snapshots.speeds(morning + timedelta(days=2)).get((a, b))[1], am.get((a, b))[1])
                self.assertNotEqual(am.get((a, b))[1], snapshots.speeds(morning + timedelta(minutes=5)).get((a, b))[1])
                with patch("app.routers.v1.datetime") as clock:
                    clock.now.return_value = morning
                    result = self.client.get(f"/v1/traffic?bbox={MOSCOW_BOUNDS}&zoom=15")
                    self.assertEqual("fixture", result.headers["X-Navigator-Traffic-Source"])
                    items = result.json()["features"]
                    self.assertEqual(3, len(items))
                    self.assertEqual("fixture-sim-1-f", items[0]["id"])
                    self.assertEqual(am.get((a, b))[1], items[0]["properties"]["speedKph"])
                    self.assertIn("Имитация", self.client.get("/v1/health").json()["sources"][1]["note"])
                with patch.object(settings, "app_env", "production"):
                    self.assertEqual({}, snapshots.speeds(morning))
                    self.assertEqual([], self.client.get(f"/v1/traffic?bbox={MOSCOW_BOUNDS}&zoom=15").json()["features"])
                with patch.object(settings, "traffic_snapshot_path", "unavailable"):
                    self.assertFalse(settings.simulate_traffic)

    def test_osm_works_are_separate_from_live_events(self):
        now = datetime.now(timezone.utc)
        coords = [(37.6, 55.75), (37.61, 55.76)]
        tags = {"highway": "construction", "construction": "secondary"}
        self.assertIsNone(feature(3, {**tags, "opening_date": "2020"}, coords, now))
        self.assertIsNone(feature(3, {**tags, "construction": "footway"}, coords, now))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "roadworks.json"
            with patch.multiple(settings, app_env="production", osm_roadworks_path=str(path), events_snapshot_path=None):
                for days, expected in [(1, 200), (8, 500)]:
                    stamp = now - timedelta(days=days)
                    works = EventsResponse(requestId="osm", generatedAt=stamp, features=[feature(3, tags, coords, stamp)])
                    path.write_text(works.model_dump_json(by_alias=True))
                    result = self.client.get(f"/v1/events?bbox={MOSCOW_BOUNDS}")
                    self.assertEqual(expected, result.status_code)
                    if expected == 200:
                        self.assertEqual("osm-work-3", result.json()["features"][0]["id"])
                        self.assertEqual(500, self.client.get("/v1/events?bbox=37.7,55.75,37.71,55.76").status_code)
                        sources = self.client.get("/v1/health").json()["sources"]
                        self.assertEqual("offline", next(s for s in sources if s["id"] == "events")["state"])

    def test_sync_keeps_valid_snapshot_after_bad_update(self):
        now = datetime.now(timezone.utc)
        body = {"requestId": "feed", "generatedAt": now.isoformat(), "features": []}

        def provider(request):
            self.assertEqual("Bearer test", request.headers["authorization"])
            return httpx.Response(200, json=body)

        with TemporaryDirectory() as directory, httpx.Client(transport=httpx.MockTransport(provider)) as client:
            path = Path(directory) / "events.json"
            args = (client, "events", "https://provider.example/events", "test", path)
            self.assertEqual(0, download(*args))
            initial = path.read_bytes()
            for seconds in (10, 300, -120):
                body["generatedAt"] = (now - timedelta(seconds=seconds)).isoformat()
                with self.assertRaises(ValueError):
                    download(*args)
                self.assertEqual(initial, path.read_bytes())
            self.assertEqual([path], list(path.parent.iterdir()))

    def test_event_snapshot_distinguishes_empty_stale_and_missing(self):
        now = datetime.now(timezone.utc)
        before = (now - timedelta(seconds=30)).isoformat()
        event = {"type": "Feature", "id": "line", "geometry": {
            "type": "LineString", "coordinates": [[37.5, 55.75], [37.7, 55.75]],
        }, "properties": {"type": "roadworks", "severity": 2, "description": "Ремонт",
                          "confidence": .7, "validFrom": before}}
        expired = {**event, "id": "point", "geometry": {"type": "Point", "coordinates": [37.6, 55.75]},
                   "properties": {**event["properties"], "validTo": now.isoformat()}}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "events.json"

            def write(stamp, features):
                path.write_text(json.dumps({"requestId": "provider", "generatedAt": stamp, "features": features}))

            def events(at=now):
                return self.client.get("/v1/events", params={"bbox": MOSCOW_BOUNDS, "at": at.isoformat()})

            with patch.object(settings, "events_snapshot_path", str(path)):
                self.assertEqual("upstream_unavailable", events().json()["error"]["type"])
                write(before, [])
                self.assertEqual([], events().json()["features"])
                write(before, [event, expired])
                self.assertEqual(["line"], [item["id"] for item in events().json()["features"]])
                self.assertEqual(2, len(events(now - timedelta(seconds=1)).json()["features"]))
                write((now - timedelta(minutes=3)).isoformat(), [])
                self.assertEqual(500, events().status_code)
                sources = self.client.get("/v1/health").json()["sources"]
                self.assertEqual("stale", next(s["state"] for s in sources if s["id"] == "events"))

    def test_eta_recomputes_remaining_directed_edges_from_original_times(self):
        now = datetime.now(timezone.utc)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "traffic.json"

            def write(speed, reverse=False, stale=False):
                coords = [TURN, STATION["coordinates"]]
                data = {"requestId": "source", "coverage": 1,
                        "sampledAt": (now - timedelta(seconds=30)).isoformat(),
                        "expiresAt": (now + timedelta(seconds=-1 if stale else 60)).isoformat(),
                        "features": [{"id": "road", "properties": {"speedKph": speed, "coverage": 1, "congestion": 3},
                                      "geometry": {"coordinates": coords[::-1] if reverse else coords}}]}
                temp = path.with_suffix(".tmp")
                temp.write_text(json.dumps(data))
                temp.replace(path)

            with patch.object(settings, "traffic_snapshot_path", str(path)), \
                    patch("app.services.live_routes.request_osrm_route", return_value=OSRM_ROUTE):
                write(5)
                route = self.client.post("/v1/routes", json=REQUEST).json()["routes"][0]
                url = f"/v1/routes/{route['id']}/progress"

                def progress(position):
                    return self.client.post(url, json={"lon": position[0], "lat": position[1]}).json()

                self.assertGreater(route["durationSeconds"], 300)
                detour = {"legs": [{"steps": [
                    osrm_step("depart", [PORT["coordinates"], STATION["coordinates"]], 2000),
                    osrm_step("arrive", [STATION["coordinates"]] * 2, 0),
                ]}], "distance": 2000, "duration": 400}
                alternatives = {"code": "Ok", "routes": [*OSRM_ROUTE["routes"], detour]}
                with patch("app.services.live_routes.request_osrm_route", return_value=alternatives):
                    for avoid, first in [(False, 1800), (True, 2000)]:
                        req = {**REQUEST, "options": {"avoidTraffic": avoid}}
                        self.assertEqual(first, self.client.post("/v1/routes", json=req).json()["routes"][0]["distanceMeters"])
                self.assertAlmostEqual(route["durationSeconds"], progress(PORT["coordinates"])["remainingDurationSeconds"])
                slow = progress(TURN)
                self.assertEqual(1, slow["coverage"])
                write(50)
                fast = progress(TURN)
                self.assertAlmostEqual(10 * fast["remainingDurationSeconds"], slow["remainingDurationSeconds"])
                self.assertLess(self.client.post("/v1/routes", json=REQUEST).json()["routes"][0]["durationSeconds"],
                                route["durationSeconds"])
                self.assertEqual(0, progress(STATION["coordinates"])["coverage"])
                write(5, reverse=True)
                self.assertEqual(0, progress(TURN)["coverage"])
                write(5, stale=True)
                self.assertIsNone(progress(TURN)["trafficSampledAt"])
                self.assertEqual(300, progress(PORT["coordinates"])["remainingDurationSeconds"])
                self.assertEqual([], self.client.get("/v1/traffic", params={"bbox": BOUNDS, "zoom": 15}).json()["features"])

    def test_traffic_fixture_covers_all_levels_and_unknown_speed(self):
        with patch.multiple(settings, app_env="dev", traffic_fixture_mode="fresh"):
            response = self.client.get("/v1/traffic", params={"bbox": BOUNDS, "zoom": 15})
            status = self.client.get("/v1/health").json()
        self.assertEqual("fixture", response.headers["X-Navigator-Traffic-Source"])
        data = response.json()
        properties = [feature["properties"] for feature in data["features"]]
        self.assertEqual(set(range(5)), {item["congestion"] for item in properties if item["coverage"]})
        self.assertTrue(any(item["speedKph"] == 0 and item["coverage"] > 0 for item in properties))
        self.assertTrue(any(item["speedKph"] is None and item["coverage"] == 0 for item in properties))
        self.assertEqual(0.79, data["coverage"])
        self.assertEqual(data["coverage"], status["coverageRatio"])

    def test_traffic_fixture_filters_bbox_and_generalizes_at_low_zoom(self):
        with patch.multiple(settings, app_env="dev", traffic_fixture_mode="fresh"):
            # Маленький bbox пересекает линию у морпорта, не включая её вершины.
            nearby = self.client.get(
                "/v1/traffic", params={"bbox": "39.71959,43.58100,39.71961,43.58103", "zoom": 8},
            ).json()
            outside = self.client.get("/v1/traffic", params={"bbox": "0,0,1,1", "zoom": 15}).json()
        self.assertEqual(["fixture-seaport"], [feature["id"] for feature in nearby["features"]])
        self.assertEqual(2, len(nearby["features"][0]["geometry"]["coordinates"]))
        self.assertEqual((0, []), (outside["coverage"], outside["features"]))

    def test_traffic_selects_only_active_region(self):
        for region, active, inactive in (("moscow", MOSCOW_BOUNDS, BOUNDS), ("sochi", BOUNDS, MOSCOW_BOUNDS)):
            with self.subTest(region=region), patch.multiple(
                settings, navigator_test_region=region, traffic_fixture_mode="stale",
            ):
                response = self.client.get("/v1/traffic", params={"bbox": active, "zoom": 15})
                self.assertEqual("fixture", response.headers["X-Navigator-Traffic-Source"])
                data = response.json()
                properties = [feature["properties"] for feature in data["features"]]
                self.assertEqual(set(range(5)), {item["congestion"] for item in properties if item["coverage"]})
                self.assertTrue(any(item["speedKph"] is None and item["coverage"] == 0 for item in properties))
                health = self.client.get("/v1/health").json()
                self.assertLess(datetime.fromisoformat(data["expiresAt"]), datetime.fromisoformat(health["checkedAt"]))
                outside = self.client.get("/v1/traffic", params={"bbox": inactive, "zoom": 15}).json()
                self.assertEqual((0, []), (outside["coverage"], outside["features"]))

    def test_stale_fixture_has_expired_and_is_disabled_outside_dev(self):
        with patch.multiple(settings, app_env="dev", traffic_fixture_mode="stale"):
            data = self.client.get("/v1/traffic", params={"bbox": BOUNDS, "zoom": 15}).json()
            health = self.client.get("/v1/health").json()
        self.assertTrue(data["features"])
        self.assertLess(datetime.fromisoformat(data["expiresAt"]), datetime.fromisoformat(health["checkedAt"]))
        self.assertEqual("stale", next(source for source in health["sources"] if source["id"] == "traffic")["state"])
        with patch.multiple(settings, app_env="staging", traffic_fixture_mode="stale"):
            response = self.client.get("/v1/traffic", params={"bbox": BOUNDS, "zoom": 15})
        self.assertNotIn("X-Navigator-Traffic-Source", response.headers)
        self.assertEqual([], response.json()["features"])

    def test_rate_limit_returns_retry_after(self):
        with patch("app.services.contract_http.monotonic", return_value=100):
            for _ in range(3):
                self.assertEqual(200, self.client.get("/v1/health").status_code)
            limited = self.client.get("/v1/health")
        self.assertEqual(429, limited.status_code)
        self.assertEqual("rate_limited", limited.json()["error"]["type"])
        self.assertGreater(int(limited.headers["Retry-After"]), 0)
        with patch("app.services.contract_http.monotonic", return_value=100 + int(limited.headers["Retry-After"])):
            self.assertEqual(200, self.client.get("/v1/health").status_code)

    def test_progress_rate_limit_is_shared_across_ids(self):
        with patch("app.services.contract_http.monotonic", return_value=100):
            with self.assertLogs("app.routers.v1"):
                responses = [self.client.post(f"/v1/routes/{i}/progress", json={"lon": 37.6, "lat": 55.7})
                             for i in range(11)]
            self.assertEqual([404] * 10 + [429], [r.status_code for r in responses])
            self.assertEqual("1", responses[-1].headers["Retry-After"])

    def test_demo_mounted_only_in_dev(self):
        code = (
            "from fastapi.testclient import TestClient\n"
            "from app.main import app\n"
            "client = TestClient(app)\n"
            "print(client.get('/').status_code, client.get('/demo/health').status_code,"
            " client.get('/v1/health').status_code)\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=Path(__file__).parent,
            env={**environ, "APP_ENV": "staging"},
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual("404 404 200", result.stdout.strip(), result.stderr)

    def test_demo_reverse_has_distance_and_health_coverage(self):
        lon, lat = PORT["coordinates"]
        place = self.client.get("/demo/reverse", params={"lon": lon, "lat": lat}).json()
        self.assertIn("Рядом с", place["title"])
        self.assertIn("км", place["title"])
        health = self.client.get("/demo/health")
        self.assertEqual(200, health.status_code)
        self.assertEqual(0.67, health.json()["dataSource"]["coverageRatio"])

    def test_demo_traffic_snaps_and_falls_back(self):
        self.addCleanup(sochi_seed._snapped_geometry.clear)
        self.addCleanup(sochi_seed._snap_retry_at.clear)
        snapped = [GeoPoint(lat=43.0, lon=39.0), GeoPoint(lat=43.1, lon=39.1)]
        with patch("app.services.sochi_seed.snap_points_to_road", new=AsyncMock(return_value=snapped)) as osrm:
            data = self.client.get("/demo/traffic").json()
        self.assertEqual(
            [{"lat": 43.0, "lon": 39.0}, {"lat": 43.1, "lon": 39.1}],
            data["segments"][0]["geometry"],
        )
        self.assertEqual(3, osrm.await_count)

        with patch("app.services.sochi_seed.snap_points_to_road", new=AsyncMock(return_value=snapped)) as cached:
            self.client.get("/demo/traffic")
        cached.assert_not_called()

        sochi_seed._snapped_geometry.clear()
        sochi_seed._snap_retry_at.clear()
        with patch(
            "app.services.sochi_seed.snap_points_to_road",
            new=AsyncMock(side_effect=httpx.ConnectError("offline")),
        ):
            fallback = self.client.get("/demo/traffic").json()
        self.assertEqual(3, len(fallback["segments"][0]["geometry"]))
        self.assertEqual(2, len(fallback["segments"][1]["geometry"]))

    def test_demo_web_stand_has_map_controls(self):
        page = self.client.get("/")
        self.assertEqual(200, page.status_code)
        for marker in (
            "btn-mode-start", "btn-mode-dest", "start-lat", "start-lon",
            "dest-lat", "dest-lon", "applyPreset", "/demo/routes", "simulate-stale",
        ):
            self.assertIn(marker, page.text)
        self.assertNotIn("'/v1/", page.text)

    def test_demo_sample_route_uses_haversine_distance(self):
        route = sochi_seed.build_sample_routes(
            GeoPoint(lat=43.581127, lon=39.718641),
            GeoPoint(lat=43.591286, lon=39.728483),
        )[0]
        self.assertGreater(route.distance_meters, 100)
        self.assertLess(route.distance_meters, 5_000)
        self.assertAlmostEqual(route.duration_seconds, route.distance_meters / 12.0, delta=0.2)
