from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    navigator_region: Literal["moscow", "sochi"] | None = None
    region_name: str = "Sochi"
    navigator_test_region: Literal["sochi", "moscow"] = "sochi"
    sochi_min_lon: float = 39.55
    sochi_min_lat: float = 43.35
    sochi_max_lon: float = 40.35
    sochi_max_lat: float = 43.85
    traffic_ttl_seconds: int = 60
    traffic_fixture_mode: Literal["off", "fresh", "stale"] = "off"
    osrm_base_url: str = "http://localhost:5000"
    osrm_walk_base_url: str | None = None
    osrm_bike_base_url: str | None = None
    osrm_timeout_seconds: float = 5.0
    navigator_api_keys: str = ""
    route_db_path: str | None = None
    geocoder_db_path: str | None = None
    events_snapshot_path: str | None = None
    osm_roadworks_path: str | None = None
    events_ttl_seconds: int = 120
    traffic_snapshot_path: str | None = None
    simulation_network: str | None = None
    simulation_time: Literal["clock", "morning", "evening"] = "clock"

    @property
    def simulate_traffic(self) -> bool:
        return bool(self.app_env == "dev"
                    and self.simulation_network and self.traffic_fixture_mode == "off"
                    and not self.traffic_snapshot_path)

    @property
    def sochi_bounds(self):
        return self.sochi_min_lon, self.sochi_min_lat, self.sochi_max_lon, self.sochi_max_lat

    @property
    def active_region(self) -> Literal["sochi", "moscow"]:
        if self.app_env == "dev":
            return self.navigator_test_region
        if self.app_env == "staging-moscow":
            return "moscow"
        if self.navigator_region:
            return self.navigator_region
        return "moscow" if self.app_env == "production" else "sochi"


settings = Settings()
