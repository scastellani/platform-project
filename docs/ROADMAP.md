# Roadmap

How to keep this growing: each item adds one capability to the **same** system, ships as
a PR with its own tests, updates the README status table, and, if it can break,
gets a runbook and a drill. Pick from the top; each is roughly a weekend or less.

## Next up: make the 🟡s green
1. **Push to GitHub + turn on the guardrails.** Branch protection, merge queue, `ci-ok` as
   the required check, `production` environment with required reviewers
   ([repo-settings](repo-settings.md)). Get the first green CI run and screenshot it.
2. **`pulumi preview` for real.** `pulumi login s3://…`, `pulumi stack init dev`,
   `pulumi preview --policy-pack ../policy`. Then deliberately set `publicly_accessible=True`
   and capture CrossGuard failing the preview. That's the receipt for policy-as-code.
3. **One real `pulumi up` → deploy → `pulumi destroy`** on free tier with a billing alarm.
   Capture the pipeline run, the ALB `/ready`, and the destroy. Note: NAT gateways and the ALB
   bill by the hour, so destroy the same day.

## Reliability
- **Activity heartbeats.** The worker-crash drill took about 28s to recover because the in-flight
  activity had to hit its 30s `start_to_close_timeout`. A `heartbeat_timeout` detects a dead
  worker in seconds.
- **Transactional outbox** for async transfers: write the "start workflow" intent in the same
  DB transaction as the transfer row, and have a relay start workflows from it. Removes the
  commit-then-crash gap ([ADR 0002](adr/0002-idempotency-and-exactly-once.md)).
- **Load test with k6** and a written capacity model: requests/s per task vs pool size vs RDS
  `max_connections`.
- **Backup restore drill:** RDS point-in-time restore into a new instance, run the ledger
  invariant query against it, and time it. That's your real RPO/RTO.
- **Chaos:** kill Postgres mid-transfer; Temporal outage while the async flag is on.

## Observability
- **OpenTelemetry traces** API → Temporal → activity → SQL, with `request_id` as a span
  attribute. Then exemplars from latency histograms to traces.
- Ship JSON logs to Loki and link log lines from Grafana panels.
- Worker/Temporal SLO: "99% of async transfers reach a terminal state within 60s".
- Datadog translation doc: same SLOs/monitors expressed as Datadog SLOs + monitors (the
  concepts carry over 1:1).

## Security
- **Auth0 (OIDC/JWT)** on the API; admin scope for `/flags`; idempotency keys scoped per client.
- Split DB roles: migration role (DDL) vs app role (DML only); IAM auth to RDS.
- VPC endpoints for ECR/Secrets Manager/CloudWatch, then drop the task's 443-to-internet egress.
- HTTPS listener (ACM) + HTTP→HTTPS redirect; WAF on the ALB.
- SBOM (syft) + image signing (cosign), verified before deploy.
- SOC 2 mapping: a table of controls → where this repo produces the evidence (CODEOWNERS
  review, CI logs, CrossGuard, encryption settings).

## Delivery
- PR job: `pulumi preview` with the policy pack, posted as a PR comment (OIDC role trusted
  for `pull_request`, read-only).
- Ephemeral preview environments per PR (Compose in CI, or an ECS stack per branch).
- Canary / blue-green via CodeDeploy instead of plain rolling.
- Expand/contract migration example: rename a column across two deploys with zero downtime.

## Platform-as-product
- `cookiecutter` / Copier template for "a new service on this platform" (Dockerfile, health
  endpoints, metrics, SLO definition, CI job) and an ADR on the paved road.
- Run the worker as its own ECS service in `infra/` (currently only local).
