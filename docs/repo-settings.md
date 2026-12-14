# GitHub repository settings (the parts that aren't files)

Branch protection and environments live in GitHub settings, not in the repo. Record them
here so they're reviewable. (Roadmap: manage them as code with the Pulumi GitHub provider.)

## Branch protection / ruleset for `main`
- Require a pull request; **1 approval**; dismiss stale approvals on new commits.
- Require review from Code Owners (`.github/CODEOWNERS`).
- Required status check: **`ci-ok`**. It's the single aggregate job, so adding CI jobs
  never means editing branch protection.
- **Require merge queue** (merge method: squash). CI runs on `merge_group`, so each PR is
  re-tested on top of everything queued ahead of it.
- Block force pushes and deletions. Require linear history.

## Environments
| Environment | Protection | Variables |
|---|---|---|
| `dev` | none (auto-deploys after merge) | see below |
| `production` | **Required reviewers** (you) + "prevent self-review" if you have a second reviewer; deployment branches: `main` only | see below |

Variables per environment (values from `cd infra && pulumi stack output --stack <env>`):

| Variable | From |
|---|---|
| `AWS_REGION` | `us-east-1` |
| `DEPLOY_ROLE_ARN` | `github_deploy_role_arn` |
| `ECR_REPOSITORY_URL` | `ecr_repository_url` |
| `ECS_CLUSTER` | `ecs_cluster` |
| `ECS_SERVICE` | `ecs_service` |
| `TASK_FAMILY` | `task_family` |
| `PRIVATE_SUBNETS` | `private_subnet_ids` joined with commas |
| `TASK_SG` | `task_security_group_id` |
| `ALB_DNS` | `alb_dns` |

These are **variables, not secrets**: none of them grants access. Access comes only from the
OIDC trust policy, which accepts tokens from `repo:<owner>/<repo>:environment:<env>`.
There are no AWS secrets in GitHub at all.

Also set `ledger-platform:githubRepo` in `infra/Pulumi.<stack>.yaml` and replace `@OWNER`
in `.github/CODEOWNERS`.
