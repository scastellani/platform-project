import uuid


def test_metrics_use_route_template_not_raw_path(client, make_account):
    acct = make_account()
    client.get(f"/accounts/{acct}")
    body = client.get("/metrics").text
    assert 'route="/accounts/{account_id}"' in body
    assert acct not in body  # no per-ID time series


def test_latency_histogram_has_slo_bucket(client):
    client.get("/health")
    assert 'http_request_duration_seconds_bucket{le="0.3"' in client.get("/metrics").text


def test_pool_metrics_exposed(client):
    body = client.get("/metrics").text
    assert "ledger_db_pool_checked_out" in body
    assert "ledger_db_pool_capacity" in body


def test_flag_flip_routes_to_async(client, make_account, monkeypatch):
    """Deploy != release: same code, behaviour changes with a flag flip."""
    started = []

    async def fake_start(transfer_id):
        started.append(transfer_id)

    monkeypatch.setattr("ledger.api.transfers._start_workflow", fake_start)
    a, b = make_account(), make_account()
    assert client.put("/flags/async_transfers", json={"enabled": True}).status_code == 200

    r = client.post(
        "/transfers",
        json={"source_account_id": a, "destination_account_id": b, "amount_cents": 1},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert r.status_code == 202
    assert r.json()["mode"] == "async"
    assert r.json()["status"] == "pending"
    assert len(started) == 1
