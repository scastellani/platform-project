# infra: Pulumi (Python) for AWS

| Module | What |
|---|---|
| `network.py` | VPC, public subnets (ALB + NAT only), private subnets (tasks + RDS), SG chain ALB → task → DB |
| `database.py` | RDS Postgres 16: private, encrypted, TLS forced, RDS-managed password (Secrets Manager) |
| `service.py` | ECR (immutable tags, scan on push), ECS Fargate behind ALB, least-privilege exec/task roles, circuit-breaker rollback |
| `github_oidc.py` | GitHub OIDC provider + deploy role trusted only for `repo:<owner>/<repo>:environment:<env>` |
| `Pulumi.dev.yaml` / `Pulumi.prod.yaml` | Same code, different config: NAT per AZ, Multi-AZ, deletion protection, sizes |

## Test without AWS (free)
```bash
uv sync && uv run pytest
```
Runs the real program against Pulumi's mock engine and asserts the security properties
(private RDS, SG-to-SG only, no wildcard IAM actions, OIDC trust pinned, everything tagged)
and that every resource passes the CrossGuard rules in `../policy`.

## Real preview / deploy
Never long-lived keys: use `aws sso login` (IAM Identity Center) locally.
```bash
# Remote state with locking, in a bucket you control (versioned + encrypted):
pulumi login s3://<state-bucket>?region=us-east-1&awssdk=v2
pulumi stack init dev                      # secrets provider: --secrets-provider awskms://alias/pulumi
pulumi preview --stack dev --policy-pack ../policy
pulumi up --stack dev
# ...take your screenshots...
pulumi destroy --stack dev                 # same day: NAT gateway + ALB bill hourly
```
**Cost guardrail:** create an AWS Budget with an email alert (for example $10) *before* the
first `up`. RDS `db.t4g.micro` is free-tier eligible; NAT gateways and ALBs are not.

The ECS service starts with image tag `:bootstrap`, which doesn't exist, so the service won't
stabilise until the deploy pipeline pushes a real image. Either run the pipeline right after
`pulumi up`, or push an image tagged `bootstrap` once.
