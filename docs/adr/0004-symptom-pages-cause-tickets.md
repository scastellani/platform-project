# ADR 0004: Page on SLO burn (symptoms); ticket on causes

**Status:** accepted · 2026-12-09

## Context
Alerting on every cause (CPU, pool usage, error log lines) creates noise: most cause
signals don't hurt users, and on-call learns to ignore pages. Alerting only on raw error
rate is either too twitchy (short window) or too slow (long window).

## Decision
- **Pages** come from multi-window, multi-burn-rate SLO alerts (Google SRE Workbook):
  14.4× over 1h and 5m, 6× over 6h and 30m. Plus "the service is down" (`up == 0`).
- **Tickets** come from cause signals (pool saturation, pool timeouts) and slow budget burn
  (1× over 3d and 6h).
- Alertmanager inhibits a ticket while a page for the same SLO is firing: one incident, one
  notification.
- SLOs are defined once in `scripts/gen_slo_rules.py`; the rules file is generated, and CI
  fails if it's stale. Alert rules have unit tests (`promtool test rules`).

## Consequences
- Verified in the pool-exhaustion drill: both fast-burn pages reached the pager receiver and
  the pool-timeout cause went to the ticket receiver.
- Every alert carries a `runbook` annotation that points at a file in this repo.
