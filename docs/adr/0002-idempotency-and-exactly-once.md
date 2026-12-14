# ADR 0002: Idempotency and exactly-once money movement

**Status:** accepted · 2026-12-09

## Context
Networks fail after the server commits but before the client hears back, so clients retry.
Temporal retries activities after worker crashes. Either way, the same operation *will* be
attempted more than once. For a ledger, "at least once" means "sometimes twice".

## Decision
Enforce exactly-once **in the database**, with unique constraints, not in application memory:

1. **Request level:** `transfers.idempotency_key UNIQUE`. `INSERT ... ON CONFLICT DO NOTHING`;
   on conflict, return the original transfer (`Idempotency-Replayed: true`). A different body
   with the same key returns 422. Concurrent duplicates are serialized by the unique index
   itself, with no app-level locking.
2. **Step level:** `ledger_entries UNIQUE (transfer_id, leg)`. Each leg (debit/credit/refund)
   inserts its entry and updates the balance in one transaction. A retry hits the conflict
   and becomes a no-op. This is what makes Temporal's at-least-once activity execution
   *effectively* exactly-once.
3. **Workflow level:** workflow ID = `transfer-<id>` with `REJECT_DUPLICATE`, so a transfer can
   never get two sagas.

Sync path: all-or-nothing in one transaction. A business failure (insufficient funds, frozen
account) rolls back completely and **does not consume the key**, so the client can fix the
problem and retry with the same key.

Locking: accounts are locked in sorted ID order with `FOR NO KEY UPDATE`. **Found by test:**
plain `FOR UPDATE` still deadlocked opposing transfers, because the FK check on the transfer
insert takes `FOR KEY SHARE` on both accounts in *unsorted* order, and `FOR UPDATE` conflicts
with it. `FOR NO KEY UPDATE` is the correct strength for a non-key column update and doesn't
conflict. Regression test: `test_opposing_concurrent_transfers_do_not_deadlock`.

## Consequences
- Invariant, tested: every balance equals the sum of its ledger entries, and the ledger sums to
  zero (`test_ledger_invariants_hold`).
- Known gap: the async path commits the transfer row and *then* starts the workflow. A crash
  in between leaves a `pending` row with no saga until the client retries (which heals it).
  The full fix is a transactional outbox (see ROADMAP).
- Idempotency keys are global; they should be scoped per client once auth exists.
