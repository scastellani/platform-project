# Runbook: SLO burn-rate alert

**Alerts:** `Ledger{Latency,Availability}SLO{Fast,Slow,Budget}Burn`

| Alert | Meaning | Response |
|---|---|---|
| FastBurn (page) | >14.4× budget burn over 1h and 5m: ~2% of the monthly budget gone in an hour | Act now |
| SlowBurn (page) | >6× over 6h and 30m | Act within the hour |
| BudgetBurn (ticket) | >1× over 3d and 6h: on track to miss the SLO this month | Next business day |

These are **symptom** alerts: users are affected. They don't tell you the cause. Go find it:

1. Grafana → *Ledger: SLOs & RED*. Which SLO? Which route (Rate / Errors / Duration panels)?
2. Did anything change? A deploy or flag flip: [bad-deploy](bad-deploy.md).
3. Is a cause alert firing too? Pool saturation: [db-pool-exhaustion](db-pool-exhaustion.md).
   Worker down: [saga-stuck](saga-stuck.md).
4. Still unknown: the slowest/failing route's logs, filtered by `route` and `status` (JSON logs),
   then follow a `request_id` end to end.

## Error budget policy
If the 30-day budget is exhausted, feature work on the ledger pauses and reliability work takes
priority until the budget recovers. The SLO is the contract that makes that conversation
objective rather than political.
