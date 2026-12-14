"""Typed stack config: every env difference comes from Pulumi.<stack>.yaml, never `if prod:`."""

from dataclasses import dataclass

import pulumi


@dataclass(frozen=True)
class StackConfig:
    env: str
    vpc_cidr: str
    az_count: int
    nat_gateways: int
    db_instance_class: str
    db_multi_az: bool
    db_deletion_protection: bool
    db_backup_retention_days: int
    api_desired_count: int
    api_cpu: int
    api_memory: int
    github_repo: str
    create_github_oidc_provider: bool

    @property
    def name(self) -> str:
        return f"ledger-{self.env}"

    @property
    def tags(self) -> dict[str, str]:
        # Tag everything: cost allocation, ownership, and "what stack made this?"
        return {
            "project": "ledger-platform",
            "env": self.env,
            "managed-by": "pulumi",
            "stack": pulumi.get_stack(),
        }


def load() -> StackConfig:
    c = pulumi.Config()
    return StackConfig(
        env=c.require("env"),
        vpc_cidr=c.require("vpcCidr"),
        az_count=c.require_int("azCount"),
        nat_gateways=c.require_int("natGateways"),
        db_instance_class=c.require("dbInstanceClass"),
        db_multi_az=c.require_bool("dbMultiAz"),
        db_deletion_protection=c.require_bool("dbDeletionProtection"),
        db_backup_retention_days=c.require_int("dbBackupRetentionDays"),
        api_desired_count=c.require_int("apiDesiredCount"),
        api_cpu=c.require_int("apiCpu"),
        api_memory=c.require_int("apiMemory"),
        github_repo=c.require("githubRepo"),
        create_github_oidc_provider=c.require_bool("createGithubOidcProvider"),
    )
