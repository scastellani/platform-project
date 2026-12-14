"""RDS Postgres: private, encrypted, and with a password no human or repo ever sees.

`manage_master_user_password=True` makes RDS generate the password, store it in Secrets
Manager, and rotate it. ECS injects it into the task at start; it never appears in
Pulumi state, config, CI, or this repo.
"""

from dataclasses import dataclass

import pulumi
import pulumi_aws as aws

from config import StackConfig
from network import Network


@dataclass
class Database:
    instance: aws.rds.Instance
    secret_arn: pulumi.Output[str]


def build(cfg: StackConfig, net: Network) -> Database:
    subnet_group = aws.rds.SubnetGroup(
        f"{cfg.name}-db-subnets", subnet_ids=net.private_subnet_ids, tags=cfg.tags
    )
    params = aws.rds.ParameterGroup(
        f"{cfg.name}-pg16",
        family="postgres16",
        parameters=[
            {"name": "rds.force_ssl", "value": "1"},  # TLS in transit, enforced server-side
            {"name": "log_min_duration_statement", "value": "500"},  # log slow queries
        ],
        tags=cfg.tags,
    )
    db = aws.rds.Instance(
        f"{cfg.name}-db",
        engine="postgres",
        engine_version="16",
        instance_class=cfg.db_instance_class,
        allocated_storage=20,
        max_allocated_storage=100,
        storage_type="gp3",
        storage_encrypted=True,
        db_name="ledger",
        username="ledger_admin",
        manage_master_user_password=True,
        db_subnet_group_name=subnet_group.name,
        vpc_security_group_ids=[net.db_sg.id],
        parameter_group_name=params.name,
        publicly_accessible=False,
        multi_az=cfg.db_multi_az,
        backup_retention_period=cfg.db_backup_retention_days,
        deletion_protection=cfg.db_deletion_protection,
        skip_final_snapshot=not cfg.db_deletion_protection,
        final_snapshot_identifier=f"{cfg.name}-final" if cfg.db_deletion_protection else None,
        performance_insights_enabled=True,
        auto_minor_version_upgrade=True,
        copy_tags_to_snapshot=True,
        tags=cfg.tags,
    )
    secret_arn = db.master_user_secrets.apply(lambda s: s[0]["secret_arn"])
    pulumi.export("db_endpoint", db.address)
    return Database(db, secret_arn)
