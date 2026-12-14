from fastapi import APIRouter, Query, Request
from app.models.schemas import GeoPoint, PlaceItem, SearchResponse
from app.services.sochi_seed import reverse_sochi_place, search_sochi_places

router = APIRouter(prefix="/demo", tags=["search"])


@router.get("/search", response_model=SearchResponse)
async def search_places(
    request: Request,
    query: str = Query(default="", min_length=0),
    lang: str = Query(default="ru"),
) -> SearchResponse:
    items = search_sochi_places(query)
    return SearchResponse(requestId=request.state.request_id, items=items)


@router.get("/reverse", response_model=PlaceItem)
async def reverse_geocode(
    request: Request,
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
) -> PlaceItem:
    return reverse_sochi_place(lat, lon)
