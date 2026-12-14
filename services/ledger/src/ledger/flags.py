"""DB-backed feature flags with a short in-process cache.

Deploy != release: code for a feature ships dark behind a flag, and turning it on (or
off, as a kill switch) is a data change, not a deploy. The 5s TTL bounds how long a
flip takes to reach every task without a DB read on every request.
"""

import time

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ledger.models import FeatureFlag

ASYNC_TRANSFERS = "async_transfers"  # route transfers through the Temporal saga

_TTL_SECONDS = 5.0
_cache: dict[str, tuple[bool, float]] = {}


def is_enabled(session: Session, key: str, default: bool = False) -> bool:
    now = time.monotonic()
    hit = _cache.get(key)
    if hit is not None and now - hit[1] < _TTL_SECONDS:
        return hit[0]
    value = session.scalar(select(FeatureFlag.enabled).where(FeatureFlag.key == key))
    result = default if value is None else value
    _cache[key] = (result, now)
    return result


def set_flag(session: Session, key: str, enabled: bool) -> None:
    session.execute(
        insert(FeatureFlag)
        .values(key=key, enabled=enabled)
        .on_conflict_do_update(index_elements=["key"], set_={"enabled": enabled})
    )
    session.commit()
    _cache.pop(key, None)


def list_flags(session: Session) -> dict[str, bool]:
    return {f.key: f.enabled for f in session.scalars(select(FeatureFlag))}


def clear_cache() -> None:
    _cache.clear()
