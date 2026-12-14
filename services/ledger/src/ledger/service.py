"""Money movement. Shared by the synchronous API path and the Temporal saga activities.

Correctness properties (each one is tested in tests/test_transfers.py):
  * Idempotency: a retried request with the same Idempotency-Key never moves money twice
    (unique index on transfers.idempotency_key).
  * Exactly-once legs: each leg (debit/credit/refund) of a transfer applies at most once
    (unique (transfer_id, leg) on ledger_entries) -- this is what makes Temporal activity
    retries safe.
  * No overdrafts: guarded in the UPDATE and backstopped by a CHECK constraint. Only the
    system account (which funds everything) may go negative, so the whole ledger sums to
    zero and every balance equals the sum of its ledger entries.
  * No deadlocks between opposing transfers: accounts are locked in a consistent order.
  * Sync path is all-or-nothing: a failed attempt rolls back entirely, so it does not
    consume its idempotency key (the client can fix the problem and retry the same key).
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ledger.models import SYSTEM_ACCOUNT_ID, Account, LedgerEntry, Transfer


class TransferError(Exception):
    """Business-rule failure. Not retryable: retrying will not change the outcome."""

    code = "transfer_error"


class AccountNotFound(TransferError):
    code = "account_not_found"


class AccountNotActive(TransferError):
    code = "account_not_active"


class InsufficientFunds(TransferError):
    code = "insufficient_funds"


class IdempotencyConflict(TransferError):
    code = "idempotency_conflict"


class InvalidTransfer(TransferError):
    code = "invalid_transfer"


@dataclass(frozen=True)
class TransferRequest:
    idempotency_key: str
    source_account_id: uuid.UUID
    destination_account_id: uuid.UUID
    amount_cents: int


def get_or_create_transfer(
    session: Session, req: TransferRequest, mode: str
) -> tuple[Transfer, bool]:
    """Insert the transfer row, or return the existing one for this idempotency key.

    Two concurrent requests with the same key: Postgres blocks the second INSERT on the
    unique index until the first commits, then ON CONFLICT DO NOTHING returns no row and
    we read the winner's row. No application-level locking needed.
    """
    if req.source_account_id == req.destination_account_id:
        raise InvalidTransfer("source and destination must differ")
    if req.amount_cents <= 0:
        raise InvalidTransfer("amount must be positive")
    ids = {req.source_account_id, req.destination_account_id}
    found = set(session.scalars(select(Account.id).where(Account.id.in_(ids))))
    if missing := ids - found:
        raise AccountNotFound(f"account(s) not found: {', '.join(map(str, sorted(missing)))}")

    new_id = session.execute(
        insert(Transfer)
        .values(
            id=uuid.uuid4(),
            idempotency_key=req.idempotency_key,
            source_account_id=req.source_account_id,
            destination_account_id=req.destination_account_id,
            amount_cents=req.amount_cents,
            mode=mode,
            status="pending",
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(Transfer.id)
    ).scalar_one_or_none()

    if new_id is None:
        existing = session.scalars(
            select(Transfer).where(Transfer.idempotency_key == req.idempotency_key)
        ).one()
        if (
            existing.source_account_id,
            existing.destination_account_id,
            existing.amount_cents,
        ) != (req.source_account_id, req.destination_account_id, req.amount_cents):
            raise IdempotencyConflict("idempotency key reused with a different request body")
        return existing, False

    return session.get_one(Transfer, new_id), True


def apply_leg(
    session: Session, transfer_id: uuid.UUID, leg: str, account_id: uuid.UUID, delta_cents: int
) -> bool:
    """Apply one leg exactly once. Returns False if it was already applied (a safe no-op).

    Must run inside a transaction: if the balance update fails, the ledger entry insert
    rolls back with it.
    """
    inserted = session.execute(
        insert(LedgerEntry)
        .values(transfer_id=transfer_id, leg=leg, account_id=account_id, amount_cents=delta_cents)
        .on_conflict_do_nothing(constraint="uq_ledger_entries_transfer_leg")
        .returning(LedgerEntry.id)
    ).scalar_one_or_none()
    if inserted is None:
        return False

    conditions = [
        Account.id == account_id,
        or_(Account.is_system, Account.balance_cents + delta_cents >= 0),
    ]
    # Refunds (compensation) must always succeed, even into a frozen account.
    if leg != "refund":
        conditions.append(Account.status == "active")

    updated = session.execute(
        update(Account)
        .where(*conditions)
        .values(balance_cents=Account.balance_cents + delta_cents)
        .returning(Account.id)
    ).scalar_one_or_none()

    if updated is None:
        account = session.get(Account, account_id)
        if account is None:
            raise AccountNotFound(f"account {account_id} not found")
        if leg != "refund" and account.status != "active":
            raise AccountNotActive(f"account {account_id} is {account.status}")
        raise InsufficientFunds(f"account {account_id} has insufficient funds")
    return True


def lock_accounts(session: Session, *account_ids: uuid.UUID) -> None:
    """Row-lock accounts in a deterministic (sorted) order.

    Transfer A->B and B->A running concurrently would otherwise each lock one row and
    wait on the other: a deadlock. Sorted lock order removes the cycle.

    Lock strength matters too: FOR NO KEY UPDATE, not FOR UPDATE. Inserting the transfer
    row takes FOR KEY SHARE on both accounts (FK check) in *unsorted* order, and FOR UPDATE
    conflicts with another transaction's KEY SHARE -- so opposing transfers deadlocked
    anyway (reproduced by test_opposing_concurrent_transfers_do_not_deadlock). We only
    change balance, a non-key column, so NO KEY UPDATE is the correct lock and is
    compatible with FK KEY SHARE locks.
    """
    ids = sorted(set(account_ids))
    found = session.scalars(
        select(Account.id)
        .where(Account.id.in_(ids))
        .order_by(Account.id)
        .with_for_update(key_share=True)  # renders FOR NO KEY UPDATE
    ).all()
    missing = set(ids) - set(found)
    if missing:
        raise AccountNotFound(f"account(s) not found: {', '.join(map(str, sorted(missing)))}")


def execute_sync_transfer(session: Session, req: TransferRequest) -> tuple[Transfer, bool]:
    """Debit + credit in ONE transaction. Returns (transfer, created).

    Order matters: lock the accounts first, then insert. On any TransferError the whole
    transaction rolls back -- including the transfer row -- so the key is not consumed.
    A replay of a key that already succeeded returns the original transfer, even if the
    sender could no longer afford it today.
    """
    try:
        lock_accounts(session, req.source_account_id, req.destination_account_id)
        transfer, created = get_or_create_transfer(session, req, mode="sync")
        if created:
            apply_leg(session, transfer.id, "debit", req.source_account_id, -req.amount_cents)
            apply_leg(session, transfer.id, "credit", req.destination_account_id, req.amount_cents)
            transfer.status = "completed"
        session.commit()
    except Exception:
        session.rollback()
        raise
    return transfer, created


def fund_from_system(session: Session, account_id: uuid.UUID, amount_cents: int) -> None:
    """Seed an account by a real transfer from the system account (keeps the ledger balanced)."""
    execute_sync_transfer(
        session,
        TransferRequest(
            f"opening-balance-{account_id}", SYSTEM_ACCOUNT_ID, account_id, amount_cents
        ),
    )


def set_transfer_status(
    session: Session, transfer_id: uuid.UUID, status: str, reason: str | None = None
) -> None:
    session.execute(
        update(Transfer)
        .where(Transfer.id == transfer_id)
        .values(status=status, failure_reason=reason)
    )
