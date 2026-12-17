from collections import OrderedDict
from math import ceil
from time import monotonic, time

from fastapi.responses import JSONResponse


# Запросов в минуту, разрешённая короткая серия.
LIMITS = {
    "/v1/search": (120, 20),
    "/v1/reverse": (120, 20),
    "/v1/routes": (30, 5),
    "/v1/routes/progress": (120, 10),
    "/v1/routes/rating": (10, 3),
    "/v1/traffic": (60, 10),
    "/v1/events": (60, 10),
    "/v1/health": (12, 3),
}
buckets: OrderedDict[tuple[str, str, str], tuple[float, float]] = OrderedDict()


def error_response(request_id, status, kind, message, retryable=False, headers=None):
    return JSONResponse(status_code=status, headers=headers, content={
        "requestId": request_id,
        "error": {"type": kind, "message": message, "retryable": retryable},
    })


def rate_limit(path: str, ip: str, api_key: str) -> tuple[bool, dict[str, str]]:
    endpoint = path
    if path.startswith("/v1/routes/") and path.endswith(("/progress", "/rating")):
        endpoint = "/v1/routes/" + path.rsplit("/", 1)[1]
    if endpoint not in LIMITS:
        return True, {}
    limit, burst = LIMITS[endpoint]
    now = monotonic()
    while buckets and next(iter(buckets.values()))[1] < now - 120:
        buckets.popitem(last=False)

    bucket = (endpoint, ip, api_key)
    tokens, last_seen = buckets.pop(bucket, (float(burst), now))
    tokens = min(burst, tokens + (now - last_seen) * limit / 60)
    allowed = tokens >= 1
    if allowed:
        tokens -= 1
    buckets[bucket] = (tokens, now)
    while len(buckets) > 4096:
        buckets.popitem(last=False)

    retry_after = max(1, ceil((1 - tokens) * 60 / limit))
    headers = {
        "X-RateLimit-Limit": str(limit),
        "X-RateLimit-Remaining": str(int(tokens)),
        "X-RateLimit-Reset": str(ceil(time() + (burst - tokens) * 60 / limit)),
    }
    if not allowed:
        headers["Retry-After"] = str(retry_after)
    return allowed, headers
