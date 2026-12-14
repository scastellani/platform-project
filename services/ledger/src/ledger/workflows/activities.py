"""Saga activities. Each is one DB transaction and is idempotent via apply_leg().

They're sync functions run on a thread pool by the worker (SQLAlchemy here is sync).
"""

import logging
import time
import uuid

from temporalio import activity
from temporalio.exceptions import ApplicationError

from ledger.config import get_settings
from ledger.db import get_sessionmaker
from ledger.models import Transfer
from ledger.service import TransferError, apply_leg, set_transfer_status

log = logging.getLogger(__name__)


def _run_leg(transfer_id: str, leg: str) -> bool:
    delay = get_settings().saga_step_delay_seconds
    if delay:
        time.sleep(delay)  # drill knob: widens the window to kill the worker mid-saga

    tid = uuid.UUID(transfer_id)
    with get_sessionmaker()() as session, session.begin():
        t = session.get_one(Transfer, tid)
        if leg == "debit":
            account, delta = t.source_account_id, -t.amount_cents
        elif leg == "credit":
            account, delta = t.destination_account_id, t.amount_cents
        else:  # refund: give the money back to the source
            account, delta = t.source_account_id, t.amount_cents
        try:
            applied = apply_leg(session, tid, leg, account, delta)
        except TransferError as exc:
            # type= must match NON_RETRYABLE in the workflow's retry policy.
            raise ApplicationError(str(exc), type=type(exc).__name__, non_retryable=True) from exc

    log.info(
        "leg %s",
        "applied" if applied else "already applied (idempotent no-op)",
        extra={"transfer_id": transfer_id, "leg": leg, "attempt": activity.info().attempt},
    )
    return applied


@activity.defn(name="debit_leg")
def debit_leg(transfer_id: str) -> bool:
    return _run_leg(transfer_id, "debit")


@activity.defn(name="credit_leg")
def credit_leg(transfer_id: str) -> bool:
    return _run_leg(transfer_id, "credit")


@activity.defn(name="refund_leg")
def refund_leg(transfer_id: str) -> bool:
    return _run_leg(transfer_id, "refund")


@activity.defn(name="mark_transfer_status")
def mark_transfer_status(transfer_id: str, status: str, reason: str | None) -> None:
    with get_sessionmaker()() as session, session.begin():
        set_transfer_status(session, uuid.UUID(transfer_id), status, reason)


ALL_ACTIVITIES = [debit_leg, credit_leg, refund_leg, mark_transfer_status]
