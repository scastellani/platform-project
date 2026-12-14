"""Traffic generator for SLO dashboards and the pool-exhaustion drill. Stdlib only.

    python scripts/load.py --minutes 5                 # healthy baseline traffic
    python scripts/load.py --minutes 5 --exhaust 30    # + 30 concurrent connection hogs

--exhaust N keeps N requests to /chaos/slow-query in flight, each holding a pooled DB
connection for 3s. The pool is 5 + 5 overflow, so real traffic starts waiting, then
timing out after 2s (503). Watch Grafana, Prometheus alerts and `docker compose logs -f
alert-sink` -- then follow docs/runbooks/db-pool-exhaustion.md.
"""

import argparse
import json
import os
import random
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

API = f"http://127.0.0.1:{os.environ.get('API_PORT', '8000')}"
stats: Counter[str] = Counter()
lock = threading.Lock()


def call(method: str, path: str, body: dict | None = None, headers: dict | None = None):
    req = urllib.request.Request(  # noqa: S310 - fixed local URL
        API + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"content-type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310
            code, data = r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        code, data = e.code, None
    except Exception:
        code, data = 0, None
    with lock:
        stats[f"{code}"] += 1
    return code, data


def user_traffic(accounts: list[str], stop: float) -> None:
    while time.time() < stop:
        a, b = random.sample(accounts, 2)
        if random.random() < 0.5:
            call("GET", f"/accounts/{a}")
        else:
            call(
                "POST",
                "/transfers",
                {"source_account_id": a, "destination_account_id": b, "amount_cents": 1},
                {"Idempotency-Key": str(uuid.uuid4())},
            )
        time.sleep(0.05)


def hog(stop: float) -> None:
    while time.time() < stop:
        call("GET", "/chaos/slow-query?seconds=3")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--minutes", type=float, default=5)
    p.add_argument("--users", type=int, default=8)
    p.add_argument("--exhaust", type=int, default=0, help="concurrent connection hogs")
    args = p.parse_args()

    accounts = [
        call("POST", "/accounts", {"name": f"load-{i}", "opening_balance_cents": 1_000_000})[1]["id"]
        for i in range(10)
    ]
    stop = time.time() + args.minutes * 60
    with ThreadPoolExecutor(max_workers=args.users + args.exhaust) as pool:
        for _ in range(args.users):
            pool.submit(user_traffic, accounts, stop)
        for _ in range(args.exhaust):
            pool.submit(hog, stop)
        while time.time() < stop:
            time.sleep(10)
            with lock:
                print(time.strftime("%H:%M:%S"), dict(sorted(stats.items())), flush=True)


if __name__ == "__main__":
    main()
