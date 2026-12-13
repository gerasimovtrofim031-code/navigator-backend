from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field


class CoverageLevel(str, Enum):
    FULL = "FULL"
    PARTIAL = "PARTIAL"
    NONE = "NONE"


class FreshnessStatus(str, Enum):
    FRESH = "FRESH"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class EventSeverity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class GeoPoint(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)


class GeoBounds(BaseModel):
    min_lat: float = Field(..., alias="minLat")
    min_lon: float = Field(..., alias="minLon")
    max_lat: float = Field(..., alias="maxLat")
    max_lon: float = Field(..., alias="maxLon")

    model_config = {"populate_by_name": True}


class ApiErrorPayload(BaseModel):
    type: str
    message: str
    request_id: str = Field(..., alias="requestId")
    retryable: bool = True

    model_config = {"populate_by_name": True}


class ApiErrorResponse(BaseModel):
    error: ApiErrorPayload


# --- Search & Reverse ---
class PlaceItem(BaseModel):
    id: str
    title: str
    subtitle: str | None = None
    location: GeoPoint
    category: str | None = None


class SearchResponse(BaseModel):
    request_id: str = Field(..., alias="requestId")
    items: list[PlaceItem]

    model_config = {"populate_by_name": True}


# --- Routes ---
class RouteOptions(BaseModel):
    avoid_tolls: bool = Field(default=False, alias="avoidTolls")
    alternatives_count: int = Field(default=1, ge=0, le=3, alias="alternativesCount")

    model_config = {"populate_by_name": True}


class RouteRequest(BaseModel):
    start: GeoPoint
    destination: GeoPoint
    options: RouteOptions = Field(default_factory=RouteOptions)


class Maneuver(BaseModel):
    type: str
    location: GeoPoint
    instruction: str
    distance_to_next_meters: float = Field(..., alias="distanceToNextMeters")

    model_config = {"populate_by_name": True}


class Route(BaseModel):
    id: str
    geometry: list[GeoPoint]
    maneuvers: list[Maneuver]
    distance_meters: float = Field(..., alias="distanceMeters")
    duration_seconds: float = Field(..., alias="durationSeconds")
    eta: datetime
    traffic_sampled_at: datetime | None = Field(default=None, alias="trafficSampledAt")

    model_config = {"populate_by_name": True}


class RoutesResponse(BaseModel):
    request_id: str = Field(..., alias="requestId")
    routes: list[Route]

    model_config = {"populate_by_name": True}


# --- Traffic & Events ---
class TrafficSegment(BaseModel):
    segment_id: str = Field(..., alias="segmentId")
    geometry: list[GeoPoint]
    speed_kph: float | None = Field(default=None, alias="speedKph")
    sampled_at: datetime | None = Field(default=None, alias="sampledAt")
    expires_at: datetime | None = Field(default=None, alias="expiresAt")
    coverage: CoverageLevel = CoverageLevel.NONE

    model_config = {"populate_by_name": True}


class TrafficResponse(BaseModel):
    request_id: str = Field(..., alias="requestId")
    segments: list[TrafficSegment]

    model_config = {"populate_by_name": True}


class RoadEvent(BaseModel):
    id: str
    type: str
    geometry: list[GeoPoint]
    severity: EventSeverity = EventSeverity.MEDIUM
    valid_from: datetime = Field(..., alias="validFrom")
    valid_to: datetime | None = Field(default=None, alias="validTo")
    description: str | None = None

    model_config = {"populate_by_name": True}


class EventsResponse(BaseModel):
    request_id: str = Field(..., alias="requestId")
    events: list[RoadEvent]

    model_config = {"populate_by_name": True}


# --- Health ---
class DataSourceStatus(BaseModel):
    last_success_at: datetime | None = Field(default=None, alias="lastSuccessAt")
    freshness: FreshnessStatus = FreshnessStatus.UNKNOWN
    coverage_ratio: float | None = Field(default=None, ge=0.0, le=1.0, alias="coverageRatio")
    safe_error_message: str | None = Field(default=None, alias="safeErrorMessage")

    model_config = {"populate_by_name": True}


class HealthResponse(BaseModel):
    status: str = "ok"
    region: str
    request_id: str = Field(..., alias="requestId")
    data_source: DataSourceStatus = Field(..., alias="dataSource")

    model_config = {"populate_by_name": True}