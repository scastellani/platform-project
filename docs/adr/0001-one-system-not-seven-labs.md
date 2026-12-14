# ADR 0001: One evolving system, not seven separate labs

**Status:** accepted · 2026-12-09

## Context
The original plan was seven independent labs (IaC, app, pipeline, SLOs, on-call, Temporal,
security). Separate labs each end in a throwaway artifact, and none of them interact. That
isn't how platform work happens: the pipeline deploys *the* service, the SLO measures *the*
service, the runbook is for *the* service's failure modes.

## Decision
Build one small, real workload (a double-entry **ledger** that moves money) and treat each lab
as a *layer* on it:

| Layer | Where |
|---|---|
| App (FastAPI/SQLAlchemy/Alembic) | `services/ledger/` |
| Durable workflows (Temporal saga) | `services/ledger/src/ledger/workflows/` |
| Local platform (Postgres, Temporal, Prometheus, Grafana, Alertmanager) | `docker-compose.yml`, `deploy/local/` |
| AWS infra (Pulumi) | `infra/` |
| Guardrails (CrossGuard) | `policy/` |
| CI/CD | `.github/workflows/` |
| Operations (runbooks, postmortems, ADRs) | `docs/` |

A fintech-shaped domain is deliberate: idempotency, exactly-once and compensation are *the*
correctness problems in money movement, so every layer has something real to protect.

## Consequences
- New work is "add a capability to the platform", never "start lab 8 from scratch".
- One `docker compose up` demonstrates everything, and so does one walkthrough in an interview.
- The monorepo needs per-component CI jobs (done: `ci.yml` jobs + a single `ci-ok` gate).
