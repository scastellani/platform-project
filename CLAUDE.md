# platform-lab: notes for AI assistants

One system (a money-moving ledger) with platform layers around it. Read README.md first.

- Python 3.12, uv per component (`services/ledger`, `infra`, `policy`), each with its own tests.
- Ledger tests need Postgres: `docker compose up -d postgres` (DB `ledger_test`).
- Another Compose project named `platform-lab` exists on this machine (C:\dev\platform-lab).
  This repo's Compose project is `ledger-platform`. Never run `docker compose -p platform-lab ...`.
- SLO rules are GENERATED: edit `scripts/gen_slo_rules.py`, then run it. Don't hand-edit the rules file.
- Schema changes = new Alembic revision (never edit an applied one). Expand/contract only.
- Money is integer cents. Exactly-once is enforced by DB unique constraints. Keep it that way.
- When adding a capability: tests + README status row + runbook if it can fail + CHANGELOG.
