from fastapi import APIRouter, Request
from app.config import settings
from app.models.schemas import HealthResponse
from app.services.sochi_seed import store

router = APIRouter(prefix="/demo", tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def get_health(request: Request) -> HealthResponse:
    return HealthResponse(
        status="ok",
        region=settings.region_name,
        requestId=request.state.request_id,
        dataSource=store.get_health_status(settings.traffic_ttl_seconds),
    )
