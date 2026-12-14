# Runbook: async transfers stuck in `pending`

**Alerts:** `TemporalWorkerDown` (page). Also: customers report transfers stuck in `pending`.

## Key fact
Temporal makes this **safe to be slow**. A pending transfer is a durable workflow with its
progress recorded. Nothing is lost while the worker is down, and when a worker comes back it
resumes from the last completed step. Each ledger leg is idempotent
(`UNIQUE(transfer_id, leg)`), so a retried step never moves money twice.
**Don't** "fix" stuck transfers by hand-editing balances. You will double-apply.

## Check
1. Worker running? `docker compose ps worker` locally / ECS service for the worker in AWS.
2. Temporal UI (http://localhost:8233 locally): *Workflows* → filter `ExecutionStatus="Running"`.
   Open one. The **pending activity** shows its attempt count and last failure.
3. Worker logs: `docker compose logs worker | grep -i error`.

## Common causes
| Symptom in Temporal UI | Cause | Action |
|---|---|---|
| No worker polling the task queue | worker down | restart / scale the worker |
| Activity attempts climbing, DB error | DB unreachable from worker | fix DB connectivity; it will catch up by itself |
| Activity attempts climbing, same app error | bug | roll back the worker image |
| Workflow `compensated` | business failure on credit (e.g. frozen account) | working as designed: money was refunded |

## Verify
- Running workflows drain; `GET /transfers/<id>` shows `completed` / `compensated` / `failed`.
- Ledger check: each transfer has at most one `debit`, one `credit`, one `refund` row.

## Drill
`python scripts/drill_worker_crash.py` SIGKILLs the worker mid-saga and asserts
exactly-once completion.
