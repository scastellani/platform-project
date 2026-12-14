# ADR 0003: Liveness vs readiness, and which one ECS gets

**Status:** accepted · 2026-12-09

## Context
The service exposes `/health` (liveness: the process is alive, no dependencies) and `/ready`
(readiness: can serve traffic, i.e. the DB answers). In Kubernetes these map cleanly: a
failing readiness probe removes a pod from the Service *without killing it*.

ECS has no such split. An ALB target-group health-check failure makes ECS **replace the
task**. If the ALB checked `/ready`, a 2-minute database blip would fail every task's check,
and ECS would kill and restart every task, adding a restart storm and cold connection pools
on top of the DB outage. Replacing tasks can't fix a database.

## Decision
- ALB target group and container health check → **`/health`**.
- `/ready` → used where "should I send traffic here?" is the real question: the deploy smoke
  test, Compose `depends_on`, and dashboards. When the DB is down, requests fail fast with a
  503 (pool timeout / `OperationalError` handlers) rather than hanging.

## Consequences
- A DB outage produces fast 503s and SLO burn alerts (correct signal), not task churn.
- A truly wedged process (event loop stuck) still fails `/health` and gets replaced.
- If we move to EKS, `/ready` becomes the readiness probe unchanged.
