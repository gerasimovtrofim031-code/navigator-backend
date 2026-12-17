import logging
import uuid
from contextlib import closing
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.config import settings
from app.models.schemas import ApiErrorPayload, ApiErrorResponse
from app.routers import health, routes, search, traffic, v1, web_ui
from app.services.contract_http import error_response, rate_limit
from app.services import geocoder, live_routes

logger = logging.getLogger(__name__)
api_keys = {key.strip() for key in settings.navigator_api_keys.split(",") if key.strip()}


def check_production():
    if not api_keys or not settings.route_db_path or not settings.osrm_base_url.strip():
        raise RuntimeError("Для production нужны API-ключи, OSRM и постоянное хранилище маршрутов")
    if settings.active_region == "moscow":
        path = geocoder.database()
        if not path:
            raise RuntimeError("Для Москвы нужен GEOCODER_DB_PATH")
        with closing(geocoder.connect(path)) as db:
            if not db.execute("SELECT 1 FROM places JOIN names ON places.rowid = names.rowid LIMIT 1").fetchone():
                raise RuntimeError("Пустой поисковый индекс Москвы")
    with closing(live_routes.open_store(settings.route_db_path)) as db, db:
        db.execute("DELETE FROM routes WHERE 0")


if settings.simulate_traffic:
    from app.services.simulation import network

    network(settings.simulation_network, settings.active_region)
if settings.app_env == "production":
    check_production()

app = FastAPI(title="Navigator Backend", version="0.3.0")
app.add_middleware(GZipMiddleware)


@app.middleware("http")
async def attach_request_id(request: Request, call_next):
    requested_id = request.headers.get("X-Request-Id")
    request_id = requested_id if requested_id and len(requested_id) <= 64 else str(uuid.uuid4())
    request.state.request_id = request_id
    path = request.url.path
    if path.startswith("/v1/"):
        response = await handle_contract_request(request, call_next, path, requested_id)
    else:
        response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    return response


async def handle_contract_request(request, call_next, path, requested_id):
    request_id = request.state.request_id
    if requested_id is not None and not 0 < len(requested_id) <= 64:
        return error_response(request_id, 400, "bad_request", "Некорректный X-Request-Id")
    path = path.rstrip("/")
    api_key = request.headers.get("X-Api-Key", "") if path != "/v1/health" else ""
    if path != "/v1/health" and api_key not in api_keys:
        return error_response(request_id, 401, "unauthorized", "Нужен действующий API-ключ")
    allowed, headers = rate_limit(path, request.client.host if request.client else "", api_key)
    if not allowed:
        return error_response(request_id, 429, "rate_limited", "Слишком много запросов", True, headers)
    try:
        response = await call_next(request)
    except Exception as exc:
        logger.error("Необработанная ошибка API: %s", type(exc).__name__)
        response = error_response(request_id, 500, "internal", "Внутренняя ошибка", True)
    response.headers.update(headers)
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    if request.url.path.startswith("/v1/"):
        bad_request = request.url.path.rstrip("/") == "/v1/search" or any(
            error["type"] == "json_invalid" for error in exc.errors()
        )
        return error_response(
            request_id, 400 if bad_request else 422,
            "bad_request" if bad_request else "validation_failed", "Некорректные параметры запроса",
        )
    body = ApiErrorResponse(
        error=ApiErrorPayload(
            type="validation_error",
            message="Некорректные параметры запроса",
            requestId=request_id,
            retryable=False,
        )
    )
    return JSONResponse(status_code=422, content=body.model_dump(by_alias=True))


@app.exception_handler(HTTPException)
async def handle_http_error(request: Request, exc: HTTPException):
    if request.url.path.startswith("/v1/"):
        kind = "not_found" if exc.status_code == 404 else "bad_request"
        return error_response(request.state.request_id, exc.status_code, kind, str(exc.detail), headers=exc.headers)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)


app.include_router(v1.router)
if settings.app_env == "dev":
    app.include_router(web_ui.router)
    app.include_router(health.router, include_in_schema=False)
    app.include_router(search.router, include_in_schema=False)
    app.include_router(routes.router, include_in_schema=False)
    app.include_router(traffic.router, include_in_schema=False)
