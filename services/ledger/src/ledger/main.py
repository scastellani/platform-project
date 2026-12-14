import logging
import time
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from ledger.api import accounts, admin, health, transfers
from ledger.config import get_settings
from ledger.logging_setup import configure_logging, request_id_var
from ledger.metrics import DB_POOL_TIMEOUTS, HTTP_LATENCY, HTTP_REQUESTS, register_pool_collector

settings = get_settings()
configure_logging(settings.log_level)
log = logging.getLogger("ledger.http")

app = FastAPI(title="ledger", version="0.1.0")
app.include_router(health.router)
app.include_router(accounts.router)
app.include_router(transfers.router)
app.include_router(admin.router)
if settings.chaos_enabled:
    app.include_router(admin.chaos_router)

register_pool_collector()


@app.middleware("http")
async def observe(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Request ID + structured access log + RED metrics, in one place."""
    rid = request.headers.get("x-request-id") or str(uuid.uuid4())
    token = request_id_var.set(rid)
    start = time.perf_counter()
    status_code = 500
    try:
        response: Response = await call_next(request)
        status_code = response.status_code
        response.headers["x-request-id"] = rid
        return response
    finally:
        elapsed = time.perf_counter() - start
        # Route *template* ("/accounts/{account_id}"), never the raw path: raw paths with
        # UUIDs would create a new time series per account and blow up Prometheus.
        route = request.scope.get("route")
        route_label = getattr(route, "path", "unmatched")
        if route_label != "/metrics":
            HTTP_REQUESTS.labels(request.method, route_label, str(status_code)).inc()
            HTTP_LATENCY.labels(request.method, route_label).observe(elapsed)
        if route_label not in ("/health", "/metrics"):
            log.info(
                "request",
                extra={
                    "method": request.method,
                    "route": route_label,
                    "status": status_code,
                    "duration_ms": round(elapsed * 1000, 1),
                },
            )
        request_id_var.reset(token)


@app.exception_handler(PoolTimeoutError)
async def pool_timeout_handler(request: Request, exc: PoolTimeoutError) -> JSONResponse:
    # Fail fast with a clear, retryable signal instead of hanging the client.
    DB_POOL_TIMEOUTS.inc()
    log.error("db pool exhausted", extra={"route": request.url.path})
    return JSONResponse(
        status_code=503,
        content={"detail": "database connection pool exhausted"},
        headers={"Retry-After": "1"},
    )


@app.exception_handler(OperationalError)
async def db_unavailable_handler(request: Request, exc: OperationalError) -> JSONResponse:
    log.error("database unavailable", extra={"route": request.url.path, "error": str(exc.orig)})
    return JSONResponse(status_code=503, content={"detail": "database unavailable"})


@app.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
