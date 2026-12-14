# Evidence: initial setup drills (2026-12-09)

Real output captured while building v0.1.0 (local Docker stack). Re-run any drill yourself and
add a dated file here. "Keep the receipts."

## 1. Worker SIGKILL mid-saga: exactly-once held
`python scripts/drill_worker_crash.py`
```
[13:32:54] restarting worker with an 8s per-step delay
[13:33:18] async transfer e415defd-… accepted with status=pending (mode=async)
[13:33:27] debit leg is in the ledger -> SIGKILL the worker NOW (credit not yet applied)
[13:33:28] worker dead. transfer status: pending, legs: ['debit']
[13:33:31] restarting worker (normal speed) -- Temporal resumes from workflow history
[13:33:59] final: status=completed legs=['debit', 'credit'] src=5800 dst=4200
[13:33:59] DRILL PASSED: completed exactly once
```
Observation: about 28s from restart to completion. The in-flight `credit_leg` activity had to
exceed its 30s `start_to_close_timeout` before Temporal retried it. Action: add activity
heartbeats (ROADMAP).

## 2. DB pool exhaustion → SLO pages
`python scripts/load.py --minutes 4 --exhaust 30` (8 user threads + 30 connection hogs)
```
13:38:20 {'200': 902, '201': 116, '503': 2401}      # cumulative responses
```
During the load, from Prometheus:
```
ledger_db_pool_checked_out = 10   (capacity 10)
firing   LedgerLatencySLOFastBurn       page
firing   LedgerAvailabilitySLOFastBurn  page
firing   LedgerDbPoolTimeouts           ticket
pending  LedgerDbPoolSaturated / *SlowBurn / *BudgetBurn
```
Alertmanager routing (`/api/v2/alerts/groups`):
```
pager    ['LedgerAvailabilitySLOFastBurn']
pager    ['LedgerLatencySLOFastBurn']
ticket   ['LedgerDbPoolTimeouts']
```
Recovery: the pool drained to 0 checked out and `/ready` returned 200 right after the load
stopped. Fast-burn alerts resolved at 18:43:48 UTC, about 5.5 min after the load ended
(the 5m short window clearing). Resolved notifications were delivered.

Finding: the chaos endpoint's own traffic was counted in the SLI. Excluded `/chaos/*`
(with the probes) from the SLO; user routes alone still breached it.

## 3. Bugs found by tests during the build
| Bug | How it showed up | Fix |
|---|---|---|
| Alembic logged "Running upgrade" but committed nothing | every test: `relation "ledger_entries" does not exist` | `lock_timeout` as a connection option, not a `SET` (which opened an outer transaction) |
| Opposing transfers deadlocked despite sorted locks | `DeadlockDetected … while locking tuple in relation "accounts"` | `FOR NO KEY UPDATE` (FK checks take `KEY SHARE`, which conflicts with `FOR UPDATE`); lock before insert |
| Response serialization on a detached instance | `DetachedInstanceError … updated_at` | serialize inside the session |
| Unknown account → 500 (FK violation) | test expected 404 | existence check before insert |
| Base image: fixable HIGH OpenSSL CVEs | Trivy exit 1 | OS patch layer in the runtime stage |

## 4. Static/offline checks (all passing)
- `services/ledger`: 26 tests (real Postgres, Temporal time-skipping test server), ruff, pip-audit clean.
- `infra`: 10 tests on Pulumi mocks; mutation-checked (public RDS and wildcard IAM both make tests fail).
- `policy`: 11 tests; the infra program passes all 7 CrossGuard rules.
- `promtool check config` + `promtool test rules`; `amtool check-config`; `actionlint` clean.
