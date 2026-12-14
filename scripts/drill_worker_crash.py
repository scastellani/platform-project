"""Drill: kill the Temporal worker mid-saga and prove the transfer completes exactly once.

    API_PORT=8001 python scripts/drill_worker_crash.py   (API_PORT defaults to 8000)

What it does:
  1. Restarts the worker with an 8s delay before each saga step (a window to kill it in).
  2. Turns on the `async_transfers` flag (release, not deploy).
  3. Starts an async transfer, waits until the debit leg is in the ledger, then
     `docker kill`s the worker -- SIGKILL, no graceful shutdown.
  4. Restarts the worker; Temporal replays the workflow history and resumes at the credit.
  5. Asserts: status=completed, exactly one debit + one credit entry, balances correct.
Pure stdlib so it runs anywhere Python and Docker do. Exit code 0 = drill passed.
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
import uuid

API = f"http://127.0.0.1:{os.environ.get('API_PORT', '8000')}"
ENV = {**os.environ, "SAGA_STEP_DELAY_SECONDS": "8"}


def call(method: str, path: str, body: dict | None = None, headers: dict | None = None) -> dict:
    req = urllib.request.Request(  # noqa: S310 - fixed local URL
        API + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"content-type": "application/json", **(headers or {})},
    )
    with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310
        return json.loads(r.read())


def compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], check=True, env=ENV)  # noqa: S603, S607


def ledger_legs(transfer_id: str) -> list[str]:
    out = subprocess.run(  # noqa: S603
        ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "ledger", "-d", "ledger",  # noqa: S607
         "-tAc", f"SELECT leg FROM ledger_entries WHERE transfer_id = '{transfer_id}' ORDER BY id"],
        check=True, capture_output=True, text=True,
    )
    return out.stdout.split()


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def main() -> int:
    log("restarting worker with an 8s per-step delay")
    compose("up", "-d", "--force-recreate", "--wait", "worker")

    call("PUT", "/flags/async_transfers", {"enabled": True})
    time.sleep(6)  # let the API's 5s flag cache expire
    src = call("POST", "/accounts", {"name": "drill-src", "opening_balance_cents": 10_000})["id"]
    dst = call("POST", "/accounts", {"name": "drill-dst"})["id"]

    t = call(
        "POST", "/transfers",
        {"source_account_id": src, "destination_account_id": dst, "amount_cents": 4_200},
        {"Idempotency-Key": f"drill-{uuid.uuid4()}"},
    )
    tid = t["id"]
    log(f"async transfer {tid} accepted with status={t['status']} (mode={t['mode']})")

    deadline = time.time() + 60
    while ledger_legs(tid) != ["debit"]:
        if time.time() > deadline:
            log("debit never landed"); return 1
        time.sleep(0.5)
    log("debit leg is in the ledger -> SIGKILL the worker NOW (credit not yet applied)")
    subprocess.run(["docker", "compose", "kill", "worker"], check=True)  # noqa: S603, S607
    log(f"worker dead. transfer status: {call('GET', f'/transfers/{tid}')['status']}, legs: {ledger_legs(tid)}")

    time.sleep(3)
    log("restarting worker (normal speed) -- Temporal resumes from workflow history")
    ENV["SAGA_STEP_DELAY_SECONDS"] = "0"
    compose("up", "-d", "--wait", "worker")

    deadline = time.time() + 90
    while (status := call("GET", f"/transfers/{tid}")["status"]) == "pending":
        if time.time() > deadline:
            log("transfer never completed"); return 1
        time.sleep(1)

    legs = ledger_legs(tid)
    src_bal = call("GET", f"/accounts/{src}")["balance_cents"]
    dst_bal = call("GET", f"/accounts/{dst}")["balance_cents"]
    log(f"final: status={status} legs={legs} src={src_bal} dst={dst_bal}")
    call("PUT", "/flags/async_transfers", {"enabled": False})

    ok = status == "completed" and legs == ["debit", "credit"] and (src_bal, dst_bal) == (5_800, 4_200)
    log("DRILL PASSED: completed exactly once" if ok else "DRILL FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
