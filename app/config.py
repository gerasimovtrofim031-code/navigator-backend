from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    region_name: str = "Sochi"
    min_lon: float = 39.55
    min_lat: float = 43.35
    max_lon: float = 40.35
    max_lat: float = 43.85
    traffic_ttl_seconds: int = 60
    osrm_base_url: str = "http://localhost:5000"
    osrm_timeout_seconds: float = 5.0


settings = Settings()