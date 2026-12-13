from fastapi import APIRouter, Request
from app.config import settings
from app.models.schemas import EventsResponse, TrafficResponse
from app.services.sochi_seed import store

router = APIRouter(prefix="/v1", tags=["traffic"])


@router.get("/traffic", response_model=TrafficResponse)
async def get_traffic(request: Request) -> TrafficResponse:
    segments = await store.get_traffic_segments(settings.traffic_ttl_seconds)
    return TrafficResponse(
        requestId=request.state.request_id,
        segments=segments,
    )


@router.get("/events", response_model=EventsResponse)
async def get_events(request: Request) -> EventsResponse:
    return EventsResponse(
        requestId=request.state.request_id,
        events=store.get_road_events(),
    )


@router.post("/traffic/refresh")
async def refresh_traffic(request: Request):
    store.refresh_now()
    return {
        "status": "refreshed",
        "requestId": request.state.request_id,
        "freshness": store.freshness(settings.traffic_ttl_seconds).value,
    }


@router.post("/traffic/simulate-stale")
async def simulate_stale_traffic(request: Request):
    store.make_stale()
    return {
        "status": "stale",
        "requestId": request.state.request_id,
        "freshness": store.freshness(settings.traffic_ttl_seconds).value,
    }