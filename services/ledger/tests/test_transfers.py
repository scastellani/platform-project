import uuid
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select, text

from ledger.models import SYSTEM_ACCOUNT_ID, LedgerEntry

SYSTEM = str(SYSTEM_ACCOUNT_ID)


def _transfer(client, src, dst, amount, key=None):
    return client.post(
        "/transfers",
        json={"source_account_id": src, "destination_account_id": dst, "amount_cents": amount},
        headers={"Idempotency-Key": key or str(uuid.uuid4())},
    )


def _balance(client, account_id):
    return client.get(f"/accounts/{account_id}").json()["balance_cents"]


def test_sync_transfer_moves_money(client, make_account):
    a, b = make_account(10_000), make_account(0)
    r = _transfer(client, a, b, 2_500)
    assert r.status_code == 201
    assert r.json()["status"] == "completed"
    assert r.json()["mode"] == "sync"
    assert _balance(client, a) == 7_500
    assert _balance(client, b) == 2_500


def test_insufficient_funds_changes_nothing_and_keeps_the_key(client, make_account):
    a, b = make_account(100), make_account(0)
    r = _transfer(client, a, b, 500, key="k-poor")
    assert r.status_code == 409
    assert _balance(client, a) == 100
    assert _balance(client, b) == 0
    # The failed attempt didn't consume the key: fund the account, retry the same key.
    _transfer(client, SYSTEM, a, 1_000)
    assert _transfer(client, a, b, 500, key="k-poor").status_code == 201


def test_frozen_destination_fails_cleanly(client, make_account):
    a, b = make_account(1_000), make_account(0)
    client.patch(f"/accounts/{b}", json={"status": "frozen"})
    r = _transfer(client, a, b, 500)
    assert r.status_code == 409
    assert _balance(client, a) == 1_000  # debit rolled back with the whole transaction


def test_replay_of_success_returns_original_even_if_unaffordable_now(client, make_account):
    a, b = make_account(1_000), make_account(0)
    first = _transfer(client, a, b, 1_000, key="spend-all")
    replay = _transfer(client, a, b, 1_000, key="spend-all")  # a now has 0
    assert replay.status_code == 200
    assert replay.json()["id"] == first.json()["id"]


def test_ledger_invariants_hold(client, make_account, session):
    """Every balance == sum of its ledger entries, and the whole ledger sums to zero."""
    accts = [make_account(5_000) for _ in range(4)]
    for i in range(20):
        _transfer(client, accts[i % 4], accts[(i + 1) % 4], 100 + i)
    _transfer(client, accts[0], accts[1], 10**9)  # fails: must leave no trace
    mismatches = session.execute(
        text(
            "SELECT a.id FROM accounts a LEFT JOIN ledger_entries e ON e.account_id = a.id "
            "GROUP BY a.id, a.balance_cents "
            "HAVING a.balance_cents <> COALESCE(SUM(e.amount_cents), 0)"
        )
    ).all()
    assert mismatches == []
    assert session.scalar(text("SELECT COALESCE(SUM(amount_cents), 0) FROM ledger_entries")) == 0


def test_idempotent_replay_does_not_double_move(client, make_account, session):
    a, b = make_account(10_000), make_account(0)
    first = _transfer(client, a, b, 1_000, key="retry-me")
    replay = _transfer(client, a, b, 1_000, key="retry-me")
    assert first.status_code == 201
    assert replay.status_code == 200
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert replay.json()["id"] == first.json()["id"]
    assert _balance(client, a) == 9_000
    # 2 legs for the opening balance + 2 for the transfer -- not 6.
    assert session.scalar(select(func.count()).select_from(LedgerEntry)) == 4


def test_idempotency_key_reuse_with_different_body_is_rejected(client, make_account):
    a, b = make_account(10_000), make_account(0)
    _transfer(client, a, b, 1_000, key="k1")
    r = _transfer(client, a, b, 2_000, key="k1")
    assert r.status_code == 422


def test_same_key_fired_concurrently_moves_money_once(client, make_account):
    a, b = make_account(10_000), make_account(0)
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(lambda _: _transfer(client, a, b, 100, key="dup"), range(10)))
    assert sorted(r.status_code for r in results) == [200] * 9 + [201]
    assert _balance(client, a) == 9_900


def test_opposing_concurrent_transfers_do_not_deadlock(client, make_account):
    """A->B and B->A at the same time: without ordered locking this deadlocks."""
    a, b = make_account(100_000), make_account(100_000)

    def go(i):
        src, dst = (a, b) if i % 2 else (b, a)
        return _transfer(client, src, dst, 7)

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(go, range(200)))
    assert all(r.status_code == 201 for r in results), {r.status_code for r in results}
    assert all(r.json()["status"] == "completed" for r in results)
    # Money is conserved.
    assert _balance(client, a) + _balance(client, b) == 200_000


def test_same_source_and_destination_rejected(client, make_account):
    a = make_account()
    assert _transfer(client, a, a, 1).status_code == 422


def test_unknown_account_is_404(client, make_account):
    a = make_account()
    assert _transfer(client, a, str(uuid.uuid4()), 1).status_code == 404


def test_missing_idempotency_key_is_rejected(client, make_account):
    a, b = make_account(), make_account()
    r = client.post(
        "/transfers",
        json={"source_account_id": a, "destination_account_id": b, "amount_cents": 1},
    )
    assert r.status_code == 422
