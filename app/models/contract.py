from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.schemas import GeoPoint


Language = Literal["ru", "en"]
LngLat = tuple[float, float]
RoadClass = Literal["motorway", "trunk", "primary", "secondary", "tertiary", "residential", "service", "other"]
ManeuverType = Literal[
    "depart", "turn_left", "turn_right", "turn_slight_left", "turn_slight_right",
    "turn_sharp_left", "turn_sharp_right", "straight", "roundabout_enter",
    "roundabout_exit", "merge", "fork_left", "fork_right", "ramp", "uturn", "arrive",
]


class Point(BaseModel):
    model_config = {"extra": "forbid"}
    type: Literal["Point"]
    coordinates: LngLat

    def to_point(self) -> GeoPoint:
        lon, lat = self.coordinates
        return GeoPoint(lon=lon, lat=lat)

    @classmethod
    def from_point(cls, point: GeoPoint) -> "Point":
        return cls(type="Point", coordinates=(round(point.lon, 6), round(point.lat, 6)))


class LineString(BaseModel):
    type: Literal["LineString"] = "LineString"
    coordinates: list[LngLat] = Field(min_length=2)


class Response(BaseModel):
    request_id: str = Field(alias="requestId")


class SearchResult(BaseModel):
    id: str
    title: str
    subtitle: str | None = None
    point: Point


class SearchResponse(Response):
    results: list[SearchResult]


class Address(BaseModel):
    formatted: str
    city: str | None = None


class ReverseResponse(Response):
    point: Point
    address: Address


class RouteOptions(BaseModel):
    avoid_tolls: bool = Field(False, alias="avoidTolls")
    avoid_traffic: bool = Field(False, alias="avoidTraffic")
    departure_at: datetime | None = Field(None, alias="departureAt")
    travel_mode: Literal["car", "walk", "bike"] = Field("car", alias="travelMode")
    lang: Language = "ru"
    units: Literal["metric", "imperial"] = "metric"


class RouteRequest(BaseModel):
    origin: Point
    destination: Point
    waypoints: list[Point] = Field(default_factory=list, max_length=10)
    options: RouteOptions = Field(default_factory=RouteOptions)


class Maneuver(BaseModel):
    type: ManeuverType
    shape_index: int = Field(alias="shapeIndex", ge=0)
    instruction: str
    road_name: str | None = Field(None, alias="roadName")
    distance_to_next_meters: float | None = Field(None, alias="distanceToNextMeters", ge=0)
    exit_number: int | None = Field(None, alias="exitNumber", ge=1)


class Route(BaseModel):
    tag: str | None = None
    id: str
    geometry: LineString
    distance_meters: float = Field(alias="distanceMeters", ge=0)
    duration_seconds: float = Field(alias="durationSeconds", ge=0)
    eta_at: datetime = Field(alias="etaAt")
    maneuvers: list[Maneuver] = Field(min_length=2)
    traffic_sampled_at: datetime | None = Field(None, alias="trafficSampledAt")
    coverage: float | None = None


class RouteResponse(Response):
    routes: list[Route] = Field(max_length=3)
    no_route_reason: str | None = Field(None, alias="noRouteReason")


class RatingRequest(BaseModel):
    stars: int = Field(strict=True, ge=1, le=5)


class RatingResponse(Response):
    stars: int = Field(ge=1, le=5)


class RouteProgressRequest(GeoPoint):
    heading: float | None = Field(None, ge=0, lt=360)
    speed_kph: float | None = Field(None, alias="speedKph", ge=0)


class MatchedRoute(BaseModel):
    distance_from_start_m: float = Field(alias="distanceFromStartM")
    off_route_m: float = Field(alias="offRouteM")


class RouteProgressResponse(Response):
    matched: MatchedRoute
    remaining_distance_m: float = Field(alias="remainingDistanceM")
    remaining_duration_seconds: float = Field(alias="remainingDurationSeconds")
    eta_at: datetime = Field(alias="etaAt")
    next_maneuver_index: int = Field(alias="nextManeuverIndex")
    traffic_sampled_at: datetime | None = Field(None, alias="trafficSampledAt")
    coverage: float | None = None


class TrafficProperties(BaseModel):
    congestion: int = Field(ge=0, le=4)
    coverage: float = Field(ge=0, le=1)
    speed_kph: float | None = Field(None, alias="speedKph", ge=0)
    free_flow_kph: float | None = Field(None, alias="freeFlowKph", ge=0)
    sampled_at: datetime | None = Field(None, alias="sampledAt")
    expires_at: datetime | None = Field(None, alias="expiresAt")
    road_class: RoadClass | None = Field(None, alias="roadClass")


class TrafficFeature(BaseModel):
    type: Literal["Feature"] = "Feature"
    id: str
    geometry: LineString
    properties: TrafficProperties


class TrafficResponse(Response):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    sampled_at: datetime = Field(alias="sampledAt")
    expires_at: datetime = Field(alias="expiresAt")
    coverage: float = Field(ge=0, le=1)
    features: list[TrafficFeature]


class EventProperties(BaseModel):
    type: Literal["accident", "roadworks", "closure", "restriction", "other"]
    severity: int = Field(ge=1, le=3)
    valid_from: datetime = Field(alias="validFrom")
    valid_to: datetime | None = Field(None, alias="validTo")
    description: str | None = None
    confidence: float | None = Field(None, ge=0, le=1)


class EventFeature(BaseModel):
    type: Literal["Feature"] = "Feature"
    id: str
    geometry: Point | LineString
    properties: EventProperties


class EventsResponse(Response):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    generated_at: datetime = Field(alias="generatedAt")
    features: list[EventFeature]


class SourceStatus(BaseModel):
    id: Literal["routes", "traffic", "events", "geocoder"]
    state: Literal["ok", "stale", "offline", "unknown"]
    last_success_at: datetime | None = Field(None, alias="lastSuccessAt")
    freshness_seconds: int | None = Field(None, alias="freshnessSeconds")
    coverage_ratio: float | None = Field(None, alias="coverageRatio")
    note: str | None = None


class HealthResponse(Response):
    checked_at: datetime = Field(alias="checkedAt")
    coverage_ratio: float = Field(alias="coverageRatio")
    sources: list[SourceStatus]
