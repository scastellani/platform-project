# Changelog

## Unreleased
- CI: first run on GitHub. Fixed the Trivy step (`aquasecurity/trivy-action@0.28.0` no longer
  resolves; tags are now `v`-prefixed) and pinned it to a commit SHA instead of a mutable tag.
- CI: gitleaks failed on pull requests with a 403 (it lists PR commits via the API); granted
  `pull-requests: read` to that job only.

## 2026-12-09: v0.1.0, platform foundation
- Ledger service: accounts, sync transfers (one transaction, idempotent), DB-backed feature flags,
  system account so the ledger always balances.
- Temporal saga for async transfers: debit → credit, refund compensation, exactly-once legs.
- Fixed (found by tests): Alembic migrations silently not committing; opposing transfers
  deadlocking via FK `KEY SHARE` vs `FOR UPDATE`; detached ORM instance on response;
  FK violation returning 500 instead of 404.
- Observability: RED metrics, generated SLO rules (latency + availability), multi-window
  burn-rate alerts with promtool unit tests, Alertmanager severity routing, Grafana as code.
- Runbooks: DB pool exhaustion, bad deploy, stuck saga, SLO burn. Postmortem template.
- Drills: pool exhaustion (pages fired), worker SIGKILL mid-saga (exactly-once held).
- Pulumi infra (VPC, RDS, ECS, ALB, ECR, GitHub OIDC) with mock-based tests.
- CrossGuard policy pack (7 mandatory rules) with tests; infra verified against it.
- CI (lint, pip-audit, tests, promtool, Trivy, gitleaks, single `ci-ok` gate) and deploy
  pipeline (build once, OIDC, migrations task, gated prod).
- Image: patched OS packages (Trivy found fixable HIGH OpenSSL CVEs in the base image).
