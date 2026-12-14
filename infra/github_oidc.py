"""GitHub Actions -> AWS with NO stored keys.

GitHub mints a short-lived OIDC token per job; AWS trusts it only if the token's `sub`
claim says it came from THIS repo's `production` environment -- i.e. after the
required-reviewer gate. A fork, another branch, or another repo can't assume the role.
"""

import pulumi
import pulumi_aws as aws

from config import StackConfig
from service import Service

GITHUB_OIDC_URL = "https://token.actions.githubusercontent.com"


def build(cfg: StackConfig, svc: Service) -> aws.iam.Role:
    account_id = aws.get_caller_identity().account_id
    provider_arn: pulumi.Input[str]
    if cfg.create_github_oidc_provider:
        provider = aws.iam.OpenIdConnectProvider(
            "github-actions",
            url=GITHUB_OIDC_URL,
            client_id_lists=["sts.amazonaws.com"],
            tags=cfg.tags,
        )
        provider_arn = provider.arn
    else:
        provider_arn = (
            f"arn:aws:iam::{account_id}:oidc-provider/token.actions.githubusercontent.com"
        )

    environment = "production" if cfg.env == "prod" else cfg.env
    trust = pulumi.Output.json_dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Federated": provider_arn},
                    "Action": "sts:AssumeRoleWithWebIdentity",
                    "Condition": {
                        "StringEquals": {
                            "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                            "token.actions.githubusercontent.com:sub": (
                                f"repo:{cfg.github_repo}:environment:{environment}"
                            ),
                        }
                    },
                }
            ],
        }
    )
    role = aws.iam.Role(
        f"{cfg.name}-gha-deploy",
        assume_role_policy=trust,
        max_session_duration=3600,
        tags=cfg.tags,
    )

    region = aws.get_region().name
    task_def_arn_prefix = f"arn:aws:ecs:{region}:{account_id}:task-definition/{cfg.name}-api:*"
    aws.iam.RolePolicy(
        f"{cfg.name}-gha-deploy-policy",
        role=role.id,
        policy=pulumi.Output.json_dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {"Effect": "Allow", "Action": "ecr:GetAuthorizationToken", "Resource": "*"},
                    {
                        "Effect": "Allow",
                        "Action": [
                            "ecr:BatchCheckLayerAvailability",
                            "ecr:InitiateLayerUpload",
                            "ecr:UploadLayerPart",
                            "ecr:CompleteLayerUpload",
                            "ecr:PutImage",
                            "ecr:BatchGetImage",
                        ],
                        "Resource": svc.repo.arn,
                    },
                    {
                        # Register/Describe task definitions are not resource-scopable in IAM.
                        "Effect": "Allow",
                        "Action": [
                            "ecs:RegisterTaskDefinition",
                            "ecs:DescribeTaskDefinition",
                        ],
                        "Resource": "*",
                    },
                    {
                        "Effect": "Allow",
                        "Action": ["ecs:UpdateService", "ecs:DescribeServices"],
                        "Resource": svc.service.id,
                    },
                    {
                        # One-off migration task before the rolling deploy.
                        "Effect": "Allow",
                        "Action": ["ecs:RunTask"],
                        "Resource": task_def_arn_prefix,
                        "Condition": {"ArnEquals": {"ecs:cluster": svc.cluster.arn}},
                    },
                    {
                        "Effect": "Allow",
                        "Action": ["ecs:DescribeTasks"],
                        "Resource": "*",
                        "Condition": {"ArnEquals": {"ecs:cluster": svc.cluster.arn}},
                    },
                    {
                        # ECS must be allowed to hand these two roles to the new tasks.
                        "Effect": "Allow",
                        "Action": "iam:PassRole",
                        "Resource": [svc.execution_role.arn, svc.task_role.arn],
                        "Condition": {
                            "StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}
                        },
                    },
                ],
            }
        ),
    )
    pulumi.export("github_deploy_role_arn", role.arn)
    return role
