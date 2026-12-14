"""Operator endpoints: feature flags and (non-prod only) failure injection.

TODO(roadmap): put these behind Auth0 JWT auth with an admin scope.
"""

from fastapi import APIRouter
from sqlalchemy import text

from ledger import flags
from ledger.db import SessionDep
from ledger.schemas import FlagUpdate

router = APIRouter(tags=["admin"])
chaos_router = APIRouter(prefix="/chaos", tags=["chaos"])


@router.get("/flags")
def get_flags(session: SessionDep) -> dict[str, bool]:
    return flags.list_flags(session)


@router.put("/flags/{key}")
def put_flag(key: str, body: FlagUpdate, session: SessionDep) -> dict[str, bool]:
    flags.set_flag(session, key, body.enabled)
    return {key: body.enabled}


@chaos_router.get("/slow-query")
def slow_query(session: SessionDep, seconds: float = 1.0) -> dict[str, float]:
    """Holds a pooled connection for `seconds`. Fire enough of these concurrently and the
    pool runs dry -- that's the DB-pool-exhaustion drill in docs/runbooks."""
    session.execute(text("SELECT pg_sleep(:s)"), {"s": min(seconds, 4.0)})
    return {"slept": seconds}
