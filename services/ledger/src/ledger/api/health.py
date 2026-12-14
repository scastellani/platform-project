"""Liveness vs readiness, deliberately separate.

/health (liveness): "is this process alive?" No dependencies. If this fails, restart me.
/ready  (readiness): "can I serve traffic right now?" Checks the DB. If this fails,
        stop routing to me -- but restarting me won't fix a DB outage, so it must
        NOT be wired to anything that kills the task. See docs/adr/0003.
"""

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from ledger.db import get_engine

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(response: Response) -> dict[str, str]:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # any failure here means "not ready"
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unavailable", "reason": type(exc).__name__}
    return {"status": "ready"}
