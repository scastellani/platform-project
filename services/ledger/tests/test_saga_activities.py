"""The saga's DB side: legs are exactly-once, compensation restores the source."""

import uuid

import pytest
from temporalio.exceptions import ApplicationError

from ledger.models import Account
from ledger.service import TransferRequest, get_or_create_transfer
from ledger.workflows import activities


@pytest.fixture
def pending_transfer(session):
    def _make(src_balance=10_000, amount=1_000):
        a = Account(name="a", balance_cents=src_balance)
        b = Account(name="b", balance_cents=0)
        session.add_all([a, b])
        session.commit()
        t, _ = get_or_create_transfer(
            session, TransferRequest(str(uuid.uuid4()), a.id, b.id, amount), mode="async"
        )
        session.commit()
        return t, a, b

    return _make


def _bal(session, acct):
    session.expire_all()
    return session.get(Account, acct.id).balance_cents


@pytest.fixture(autouse=True)
def _fake_activity_info(monkeypatch):
    class Info:
        attempt = 1

    monkeypatch.setattr(activities.activity, "info", lambda: Info())


def test_debit_retry_is_idempotent(session, pending_transfer):
    t, a, _ = pending_transfer()
    assert activities.debit_leg(str(t.id)) is True
    # Simulate Temporal retrying after the worker died before reporting success:
    assert activities.debit_leg(str(t.id)) is False
    assert _bal(session, a) == 9_000


def test_compensation_restores_source(session, pending_transfer):
    t, a, b = pending_transfer()
    activities.debit_leg(str(t.id))
    b_row = session.get(Account, b.id)
    b_row.status = "frozen"
    session.commit()

    with pytest.raises(ApplicationError) as exc:
        activities.credit_leg(str(t.id))
    assert exc.value.type == "AccountNotActive"
    assert exc.value.non_retryable

    assert activities.refund_leg(str(t.id)) is True
    assert activities.refund_leg(str(t.id)) is False  # refund is exactly-once too
    assert _bal(session, a) == 10_000
    assert _bal(session, b) == 0


def test_insufficient_funds_is_non_retryable(pending_transfer):
    t, _, _ = pending_transfer(src_balance=10, amount=1_000)
    with pytest.raises(ApplicationError) as exc:
        activities.debit_leg(str(t.id))
    assert exc.value.type == "InsufficientFunds"
    assert exc.value.non_retryable
