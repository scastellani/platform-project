"""ECR + ECS Fargate service behind an ALB, with two least-privilege IAM roles.

* Execution role: what ECS itself needs to START the task (pull the image, write logs,
  read the ONE DB secret). Not available to app code.
* Task role: what the running app may call. The app calls no AWS APIs yet, so it has no
  permissions at all -- add statements only when a feature needs them.
"""

import json
from dataclasses import dataclass

import pulumi
import pulumi_aws as aws

from config import StackConfig
from database import Database
from network import Network


@dataclass
class Service:
    repo: aws.ecr.Repository
    cluster: aws.ecs.Cluster
    service: aws.ecs.Service
    task_definition: aws.ecs.TaskDefinition
    execution_role: aws.iam.Role
    task_role: aws.iam.Role


def _assume(service: str) -> str:
    return json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Service": service},
                    "Action": "sts:AssumeRole",
                }
            ],
        }
    )


def build(cfg: StackConfig, net: Network, db: Database) -> Service:
    tags = cfg.tags
    region = aws.get_region().name

    repo = aws.ecr.Repository(
        f"{cfg.name}-ledger",
        image_tag_mutability="IMMUTABLE",  # a tag (git SHA) always means the same bytes
        image_scanning_configuration={"scan_on_push": True},
        encryption_configurations=[{"encryption_type": "AES256"}],
        tags=tags,
    )
    aws.ecr.LifecyclePolicy(
        f"{cfg.name}-ledger-lifecycle",
        repository=repo.name,
        policy=json.dumps(
            {
                "rules": [
                    {
                        "rulePriority": 1,
                        "description": "keep last 50 images",
                        "selection": {
                            "tagStatus": "any",
                            "countType": "imageCountMoreThan",
                            "countNumber": 50,
                        },
                        "action": {"type": "expire"},
                    }
                ]
            }
        ),
    )

    logs = aws.cloudwatch.LogGroup(
        f"{cfg.name}-ledger-logs", retention_in_days=30 if cfg.env == "prod" else 7, tags=tags
    )

    execution_role = aws.iam.Role(
        f"{cfg.name}-exec-role", assume_role_policy=_assume("ecs-tasks.amazonaws.com"), tags=tags
    )
    aws.iam.RolePolicy(
        f"{cfg.name}-exec-policy",
        role=execution_role.id,
        policy=pulumi.Output.json_dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        # AWS requires "*" for GetAuthorizationToken (it isn't resource-scoped).
                        "Effect": "Allow",
                        "Action": ["ecr:GetAuthorizationToken"],
                        "Resource": "*",
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "ecr:BatchGetImage",
                            "ecr:GetDownloadUrlForLayer",
                            "ecr:BatchCheckLayerAvailability",
                        ],
                        "Resource": repo.arn,
                    },
                    {
                        "Effect": "Allow",
                        "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
                        "Resource": pulumi.Output.concat(logs.arn, ":*"),
                    },
                    {
                        "Effect": "Allow",
                        "Action": ["secretsmanager:GetSecretValue"],
                        "Resource": db.secret_arn,
                    },
                ],
            }
        ),
    )
    task_role = aws.iam.Role(
        f"{cfg.name}-task-role", assume_role_policy=_assume("ecs-tasks.amazonaws.com"), tags=tags
    )

    cluster = aws.ecs.Cluster(
        f"{cfg.name}-cluster",
        settings=[{"name": "containerInsights", "value": "enabled"}],
        tags=tags,
    )

    def container_defs(args: list[str]) -> str:
        repo_url, log_group, secret_arn, db_host = args
        env = {
            "LEDGER_ENV": "prod" if cfg.env == "prod" else "dev",
            "LEDGER_DB_HOST": db_host,
            "LEDGER_DB_NAME": "ledger",
            "LEDGER_DB_USER": "ledger_admin",  # TODO(roadmap): separate app vs migration roles
        }
        return json.dumps(
            [
                {
                    "name": "api",
                    # Placeholder tag: the pipeline registers a new revision with the git SHA.
                    "image": f"{repo_url}:bootstrap",
                    "essential": True,
                    "readonlyRootFilesystem": True,
                    "user": "10001:10001",
                    "portMappings": [{"containerPort": 8000, "protocol": "tcp"}],
                    "environment": [{"name": k, "value": v} for k, v in env.items()],
                    # Injected by ECS at start from the RDS-managed secret's JSON "password" key.
                    "secrets": [
                        {"name": "LEDGER_DB_PASSWORD", "valueFrom": f"{secret_arn}:password::"}
                    ],
                    "healthCheck": {
                        "command": [
                            "CMD",
                            "python",
                            "-c",
                            "import urllib.request; urllib.request.urlopen("
                            "'http://127.0.0.1:8000/health', timeout=2)",
                        ],
                        "interval": 10,
                        "timeout": 3,
                        "retries": 3,
                        "startPeriod": 15,
                    },
                    "logConfiguration": {
                        "logDriver": "awslogs",
                        "options": {
                            "awslogs-group": log_group,
                            "awslogs-region": region,
                            "awslogs-stream-prefix": "api",
                        },
                    },
                }
            ]
        )

    task_def = aws.ecs.TaskDefinition(
        f"{cfg.name}-api",
        family=f"{cfg.name}-api",
        cpu=str(cfg.api_cpu),
        memory=str(cfg.api_memory),
        network_mode="awsvpc",
        requires_compatibilities=["FARGATE"],
        runtime_platform={"operating_system_family": "LINUX", "cpu_architecture": "ARM64"},
        execution_role_arn=execution_role.arn,
        task_role_arn=task_role.arn,
        container_definitions=pulumi.Output.all(
            repo.repository_url, logs.name, db.secret_arn, db.instance.address
        ).apply(container_defs),
        tags=tags,
    )

    alb = aws.lb.LoadBalancer(
        f"{cfg.name}-alb",
        load_balancer_type="application",
        security_groups=[net.alb_sg.id],
        subnets=net.public_subnet_ids,
        drop_invalid_header_fields=True,
        tags={**tags, "role": "public-alb"},
    )
    tg = aws.lb.TargetGroup(
        f"{cfg.name}-api-tg",
        port=8000,
        protocol="HTTP",
        target_type="ip",
        vpc_id=net.vpc.id,
        deregistration_delay=30,
        # /health, not /ready: an ALB check failure makes ECS REPLACE the task, and
        # replacing every task can't fix a database outage -- it just adds a restart
        # storm on top of it. See docs/adr/0003-liveness-vs-readiness-on-ecs.md.
        health_check={
            "path": "/health",
            "healthy_threshold": 2,
            "unhealthy_threshold": 3,
            "interval": 10,
            "timeout": 5,
            "matcher": "200",
        },
        tags=tags,
    )
    # TODO(roadmap): HTTPS listener with an ACM cert + HTTP->HTTPS redirect once there's a domain.
    aws.lb.Listener(
        f"{cfg.name}-http",
        load_balancer_arn=alb.arn,
        port=80,
        default_actions=[{"type": "forward", "target_group_arn": tg.arn}],
    )

    svc = aws.ecs.Service(
        f"{cfg.name}-api",
        cluster=cluster.arn,
        task_definition=task_def.arn,
        desired_count=cfg.api_desired_count,
        launch_type="FARGATE",
        network_configuration={
            "subnets": net.private_subnet_ids,
            "security_groups": [net.task_sg.id],
            "assign_public_ip": False,
        },
        load_balancers=[
            {"target_group_arn": tg.arn, "container_name": "api", "container_port": 8000}
        ],
        health_check_grace_period_seconds=30,
        # Rolling deploy: bring new tasks up healthy BEFORE draining old ones, and if the
        # new revision never stabilises, roll back to the last good one automatically.
        deployment_minimum_healthy_percent=100,
        deployment_maximum_percent=200,
        deployment_circuit_breaker={"enable": True, "rollback": True},
        propagate_tags="SERVICE",
        enable_execute_command=False,
        # The pipeline owns the image tag; don't let `pulumi up` roll it back to :bootstrap.
        opts=pulumi.ResourceOptions(ignore_changes=["task_definition"]),
        tags=tags,
    )

    pulumi.export("alb_dns", alb.dns_name)
    pulumi.export("ecr_repository_url", repo.repository_url)
    pulumi.export("ecs_cluster", cluster.name)
    pulumi.export("ecs_service", svc.name)
    pulumi.export("task_family", task_def.family)
    pulumi.export("private_subnet_ids", net.private_subnet_ids)
    pulumi.export("task_security_group_id", net.task_sg.id)
    return Service(repo, cluster, svc, task_def, execution_role, task_role)
