# platform-lab

A production-shaped platform built around one real workload: a **double-entry ledger that
moves money**. Each platform capability (IaC, CI/CD, SLOs, on-call, durable workflows,
policy-as-code) is a layer on that one service, not a separate toy
([why](docs/adr/0001-one-system-not-seven-labs.md)).

Stack: Python 3.12 · FastAPI · SQLAlchemy 2 · Alembic · PostgreSQL · Temporal · Docker ·
Prometheus · Grafana · Alertmanager · Pulumi (Python) · AWS (VPC, RDS, ECS Fargate, ALB, ECR) ·
CrossGuard · GitHub Actions (OIDC).

```mermaid
flowchart LR
  client([client]) -->|Idempotency-Key| api[ledger API<br/>FastAPI]
  api -->|sync: one txn| pg[(Postgres<br/>accounts · transfers<br/>ledger_entries · flags)]
  api -->|async flag on:<br/>start workflow| tmp[Temporal]
  tmp --> worker[saga worker<br/>debit → credit<br/>↺ refund]
  worker --> pg
  prom[Prometheus<br/>SLO rules] -->|scrape /metrics| api
  prom --> worker
  prom --> am[Alertmanager] -->|page / ticket| sink[pager / ticket<br/>webhooks]
  graf[Grafana<br/>dashboards as code] --> prom
```

In AWS (`infra/`): ALB in public subnets → ECS Fargate tasks in private subnets → RDS in
private subnets. Security groups reference each other (ALB SG → task SG → DB SG), the DB password
is RDS-managed in Secrets Manager, and deploys use GitHub OIDC (no stored keys).

## Status: what's verified vs. what's written

| Capability | State | Evidence |
|---|---|---|
| Ledger API: idempotency, exactly-once legs, no deadlocks, ledger invariants | ✅ runs, 26 tests on real Postgres | `services/ledger/tests/` |
| Temporal saga with compensation; survives worker SIGKILL | ✅ drill passed | `scripts/drill_worker_crash.py`, [evidence](docs/evidence/2026-12-09-setup-drills.md) |
| RED metrics, SLOs, multi-window burn alerts, routing | ✅ drill fired pages + tickets | `promtool test rules`, [evidence](docs/evidence/2026-12-09-setup-drills.md) |
| Grafana dashboard as code | ✅ provisioned | `deploy/local/grafana/` |
| Pulumi AWS program (VPC/RDS/ECS/ALB/ECR/OIDC) | 🟡 unit-tested with mocks; **not yet `pulumi up` against AWS** | `infra/tests/` |
| CrossGuard policy pack | 🟡 rules unit-tested + run against the program's resources; not yet run via the CLI | `policy/tests/` |
| CI (lint, audit, tests, promtool, Trivy, gitleaks) | ✅ green on GitHub (PR #7); first run caught 2 bugs local runs couldn't | `.github/workflows/ci.yml` |
| Deploy pipeline (OIDC, build-once-promote, prod gate, migrations task) | ⚪ written + actionlint-clean; needs AWS + repo settings | `.github/workflows/deploy*.yml`, [settings](docs/repo-settings.md) |

## Quick start (local, free)

Needs Docker and [uv](https://docs.astral.sh/uv/).

```bash
docker compose up -d --build --wait     # if port 8000 is taken: API_PORT=8001 docker compose up ...
```

| | |
|---|---|
| API + OpenAPI docs | http://localhost:8000/docs |
| Temporal UI | http://localhost:8233 |
| Grafana (dashboard: *Ledger: SLOs & RED*) | http://localhost:3000 |
| Prometheus / alerts | http://localhost:9090/alerts |
| Alertmanager | http://localhost:9093 |
| "Pager" | `docker compose logs -f alert-sink` |

Try it:
```bash
A=$(curl -s -XPOST localhost:8000/accounts -H 'content-type: application/json' \
      -d '{"name":"alice","opening_balance_cents":10000}' | jq -r .id)
B=$(curl -s -XPOST localhost:8000/accounts -H 'content-type: application/json' \
      -d '{"name":"bob"}' | jq -r .id)
curl -i -XPOST localhost:8000/transfers -H 'content-type: application/json' \
  -H 'Idempotency-Key: demo-1' -d "{\"source_account_id\":\"$A\",\"destination_account_id\":\"$B\",\"amount_cents\":2500}"
# run the same command again -> 200 + Idempotency-Replayed: true, and no money moves twice
```

## Tests
```bash
docker compose up -d postgres                  # tests use a real Postgres (ledger_test DB)
cd services/ledger && uv sync && uv run pytest && uv run ruff check .
cd infra  && uv sync && uv run pytest          # Pulumi program on mocks: no AWS needed
cd policy && uv sync && uv run pytest
python scripts/gen_slo_rules.py --check        # SLO rules generated from one definition
docker run --rm -v "$PWD/deploy/local/prometheus:/p" -w /p/tests --entrypoint promtool \
  prom/prometheus:v3.1.0 test rules slo_alerts_test.yml
```

## Drills (break it on purpose, then recover)
| Drill | Command | Runbook |
|---|---|---|
| DB pool exhaustion → SLO page | `python scripts/load.py --minutes 4 --exhaust 30` | [db-pool-exhaustion](docs/runbooks/db-pool-exhaustion.md) |
| Worker killed mid-saga → exactly-once | `python scripts/drill_worker_crash.py` | [saga-stuck](docs/runbooks/saga-stuck.md) |
| Release via flag, kill switch | `curl -XPUT localhost:8000/flags/async_transfers -d '{"enabled":true}' -H 'content-type: application/json'` | [bad-deploy](docs/runbooks/bad-deploy.md) |

## Layout
```
services/ledger/     FastAPI app, Alembic migrations, Temporal workflow + worker, tests
deploy/local/        Prometheus (rules + rule tests), Alertmanager, Grafana provisioning
infra/               Pulumi (Python): network, database, service, github_oidc + mock tests
policy/              CrossGuard policy pack + tests
scripts/             SLO rule generator, load generator, drills
.github/             CI, deploy (OIDC, gated prod), dependabot, CODEOWNERS, PR template
docs/                ADRs, runbooks, postmortems, evidence, roadmap, repo settings
```

See [docs/ROADMAP.md](docs/ROADMAP.md) for what's next, and [CHANGELOG.md](CHANGELOG.md) for what changed.
