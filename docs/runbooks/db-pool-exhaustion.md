# Runbook: DB connection pool exhaustion

**Alerts:** `LedgerDbPoolTimeouts` (ticket), `LedgerDbPoolSaturated` (ticket), usually with
`LedgerLatencySLOFastBurn` / `LedgerAvailabilitySLOFastBurn` (page).
**Severity:** sev2 if only the cause alerts fire; **sev1 if an SLO fast-burn page fires.**

## Symptoms
- Clients get `503 {"detail": "database connection pool exhausted"}` with `Retry-After: 1`.
- p99 latency is around 2s: requests wait the full `LEDGER_DB_POOL_TIMEOUT_SECONDS` before failing.
- Grafana → *Ledger: SLOs & RED* → **DB pool** panel: `checked out` is flat at `capacity`.
- `/health` is still 200 (the process is fine). `/ready` may time out.

## Why it happens
Each API process can hold at most `pool_size + max_overflow` DB connections (5 + 5 by default).
If requests hold connections longer (slow queries, lock waits, a slow DB), throughput doesn't
change but concurrency does, so the pool runs dry and new requests queue, then time out.
**The pool is a symptom amplifier. The root cause is almost always *something is holding
connections longer than usual*.**

## Check (in order, about 5 minutes)
1. **Is it every task or one?**
   `ledger_db_pool_checked_out` by instance in Prometheus. One task: a bad task, so replace it.
   All tasks: shared cause (the DB or a code path).
2. **What's holding connections?** In Postgres:
   ```sql
   SELECT pid, state, wait_event_type, wait_event, now() - query_start AS age, left(query, 80)
   FROM pg_stat_activity WHERE datname = 'ledger' AND state <> 'idle' ORDER BY age DESC;
   ```
   - Many `pg_sleep` / the same slow query: a code path or (locally) the chaos endpoint.
   - `wait_event_type = Lock`: lock contention. Find the blocker:
     `SELECT pg_blocking_pids(<pid>);`
3. **Did something just change?** Check the last deploy (GitHub Actions → deploy) and the last
   flag flips (`GET /flags`). A change in the last hour is the prime suspect.
4. **Is the DB itself slow?** RDS Performance Insights: CPU, IOPS, top SQL.

## Mitigate (stop the bleeding first, then find the cause)
| Cause | Action |
|---|---|
| Recent deploy | Roll back: redeploy the previous SHA (see [bad-deploy](bad-deploy.md)) |
| Recent flag flip | `PUT /flags/<key> {"enabled": false}` takes effect within 5s |
| Runaway query / blocker | `SELECT pg_cancel_backend(<pid>);` (or `pg_terminate_backend`) |
| Genuine load increase | Scale out tasks (`desired_count`). **Check the DB's `max_connections` first:** tasks × 10 must fit |

**Don't** just raise `pool_size`. It moves the queue into Postgres, where it's worse.

## Verify recovery
- `ledger_db_pool_checked_out` drops well below capacity; 503 rate goes to 0.
- Burn-rate alerts resolve within about 5 minutes (the short window clears).

## Escalate
Not mitigated within 15 minutes, or the DB itself is unhealthy: escalate to the DB owner, open an
incident channel, and post a status update every 30 minutes.

## Reproduce locally (the drill)
```bash
docker compose up -d
python scripts/load.py --minutes 4 --exhaust 30   # set API_PORT if not 8000
docker compose logs -f alert-sink                 # watch the page arrive
```
