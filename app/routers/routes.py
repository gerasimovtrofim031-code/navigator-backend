import logging
from fastapi import APIRouter, Request
import httpx
from app.models.schemas import RouteRequest, RoutesResponse
from app.services.osrm_router import fetch_osrm_routes
from app.services.sochi_seed import build_sample_routes

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/demo", tags=["routes"])


@router.post("/routes", response_model=RoutesResponse)
async def compute_routes(request: Request, payload: RouteRequest) -> RoutesResponse:
    try:
        routes = await fetch_osrm_routes(payload.start, payload.destination, payload.options)
        if not routes:
            routes = build_sample_routes(payload.start, payload.destination)
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        logger.warning("OSRM недоступен, используем запасной маршрут: %s", type(exc).__name__)
        routes = build_sample_routes(payload.start, payload.destination)

    return RoutesResponse(requestId=request.state.request_id, routes=routes)
