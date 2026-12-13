import uuid
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from app.models.schemas import ApiErrorPayload, ApiErrorResponse
from app.routers import health, routes, search, traffic, web_ui

app = FastAPI(title="Navigator Backend (Sochi)", version="0.2.0")


@app.middleware("http")
async def attach_request_id(request: Request, call_next):
    request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    body = ApiErrorResponse(
        error=ApiErrorPayload(
            type="validation_error",
            message="Некорректные параметры запроса",
            requestId=request_id,
            retryable=False,
        )
    )
    return JSONResponse(status_code=422, content=body.model_dump(by_alias=True))


app.include_router(web_ui.router)
app.include_router(health.router)
app.include_router(search.router)
app.include_router(routes.router)
app.include_router(traffic.router)