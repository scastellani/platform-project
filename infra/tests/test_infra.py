"""Unit tests for the Pulumi program, using Pulumi's mock runtime: no AWS, no CLI, no cost.

They pin the security properties that matter, so a refactor can't silently regress them.
"""

import json
import sys
from pathlib import Path

import pulumi
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CONFIG = {
    "env": "dev",
    "vpcCidr": "10.20.0.0/16",
    "azCount": "2",
    "natGateways": "1",
    "dbInstanceClass": "db.t4g.micro",
    "dbMultiAz": "false",
    "dbDeletionProtection": "false",
    "dbBackupRetentionDays": "1",
    "apiDesiredCount": "1",
    "apiCpu": "256",
    "apiMemory": "512",
    "githubRepo": "acme/platform-lab",
    "createGithubOidcProvider": "true",
}


class Mocks(pulumi.runtime.Mocks):
    def __init__(self) -> None:
        self.resources: list[pulumi.runtime.MockResourceArgs] = []

    def new_resource(self, args: pulumi.runtime.MockResourceArgs):
        self.resources.append(args)
        outputs = dict(args.inputs)
        outputs.setdefault("arn", f"arn:aws:mock:::{args.name}")
        if args.typ == "aws:rds/instance:Instance":
            outputs["address"] = "db.internal"
            outputs["masterUserSecrets"] = [{"secretArn": "arn:aws:secretsmanager:::db-secret"}]
        if args.typ == "aws:ecr/repository:Repository":
            outputs["repositoryUrl"] = "123.dkr.ecr.us-east-1.amazonaws.com/ledger"
        return f"{args.name}-id", outputs

    def call(self, args: pulumi.runtime.MockCallArgs):
        if args.token == "aws:index/getAvailabilityZones:getAvailabilityZones":
            return {"names": ["us-east-1a", "us-east-1b", "us-east-1c"], "zoneIds": []}
        if args.token == "aws:index/getCallerIdentity:getCallerIdentity":
            return {"accountId": "123456789012", "arn": "arn", "userId": "u"}
        if args.token == "aws:index/getRegion:getRegion":
            return {"name": "us-east-1", "id": "us-east-1", "region": "us-east-1"}
        return {}


@pytest.fixture(scope="module")
def resources():
    mocks = Mocks()
    pulumi.runtime.set_mocks(mocks, project="ledger-platform", stack="dev", preview=False)
    pulumi.runtime.set_all_config({f"ledger-platform:{k}": v for k, v in CONFIG.items()})

    @pulumi.runtime.test
    def run():
        import config
        import database
        import github_oidc
        import network
        import service

        cfg = config.load()
        net = network.build(cfg)
        db = database.build(cfg, net)
        svc = service.build(cfg, net, db)
        github_oidc.build(cfg, svc)
        return svc.service.id  # wait for the whole graph

    run()
    return mocks.resources


def of_type(resources, typ):
    return [r for r in resources if r.typ == typ]


def test_rds_is_private_encrypted_and_has_no_plaintext_password(resources):
    (db,) = of_type(resources, "aws:rds/instance:Instance")
    assert db.inputs["publiclyAccessible"] is False
    assert db.inputs["storageEncrypted"] is True
    assert db.inputs["manageMasterUserPassword"] is True
    assert "password" not in db.inputs


def test_db_only_reachable_from_task_security_group(resources):
    rules = of_type(resources, "aws:vpc/securityGroupIngressRule:SecurityGroupIngressRule")
    db_rules = [r for r in rules if r.inputs["securityGroupId"].startswith("ledger-dev-db-sg")]
    assert len(db_rules) == 1
    (rule,) = db_rules
    assert rule.inputs["fromPort"] == 5432
    assert rule.inputs["referencedSecurityGroupId"].startswith("ledger-dev-task-sg")
    assert "cidrIpv4" not in rule.inputs


def test_only_the_alb_accepts_internet_traffic(resources):
    rules = of_type(resources, "aws:vpc/securityGroupIngressRule:SecurityGroupIngressRule")
    open_rules = [r for r in rules if r.inputs.get("cidrIpv4") == "0.0.0.0/0"]
    assert {r.inputs["securityGroupId"].split("-id")[0] for r in open_rules} == {
        "ledger-dev-alb-sg"
    }
    assert sorted(r.inputs["fromPort"] for r in open_rules) == [80, 443]


def test_ecs_tasks_are_private_and_roll_back_on_bad_deploy(resources):
    (svc,) = of_type(resources, "aws:ecs/service:Service")
    assert svc.inputs["networkConfiguration"]["assignPublicIp"] is False
    assert svc.inputs["deploymentCircuitBreaker"] == {"enable": True, "rollback": True}
    assert svc.inputs["deploymentMinimumHealthyPercent"] == 100


def test_db_password_injected_from_secrets_manager_not_env(resources):
    (td,) = of_type(resources, "aws:ecs/taskDefinition:TaskDefinition")
    (container,) = json.loads(td.inputs["containerDefinitions"])
    env_names = {e["name"] for e in container["environment"]}
    assert "LEDGER_DB_PASSWORD" not in env_names
    assert container["secrets"][0]["name"] == "LEDGER_DB_PASSWORD"
    assert container["readonlyRootFilesystem"] is True
    assert container["user"] == "10001:10001"


def test_task_role_has_no_permissions(resources):
    policies = of_type(resources, "aws:iam/rolePolicy:RolePolicy")
    assert not [p for p in policies if p.inputs["role"].startswith("ledger-dev-task-role")]


def test_github_deploy_role_is_pinned_to_repo_and_environment(resources):
    roles = {r.name: r for r in of_type(resources, "aws:iam/role:Role")}
    trust = json.loads(roles["ledger-dev-gha-deploy"].inputs["assumeRolePolicy"])
    cond = trust["Statement"][0]["Condition"]["StringEquals"]
    assert (
        cond["token.actions.githubusercontent.com:sub"] == "repo:acme/platform-lab:environment:dev"
    )
    assert cond["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"


def test_no_iam_statement_grants_wildcard_actions(resources):
    for p in of_type(resources, "aws:iam/rolePolicy:RolePolicy"):
        for stmt in json.loads(p.inputs["policy"])["Statement"]:
            actions = stmt["Action"] if isinstance(stmt["Action"], list) else [stmt["Action"]]
            assert not any(a == "*" or a.endswith(":*") for a in actions), (p.name, stmt)


def test_everything_taggable_is_tagged(resources):
    skip = ("RouteTableAssociation", "SecurityGroup", "RolePolicy", "Listener", "LifecyclePolicy")
    untagged = [
        r.name for r in resources if "tags" not in r.inputs and not any(s in r.typ for s in skip)
    ]
    assert untagged == []


def test_program_passes_its_own_policy_pack(resources):
    """Run the CrossGuard rules (policy/rules.py) over every resource the program creates."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "policy"))
    from rules import RULES

    found = [
        (r.name, name, msg)
        for r in resources
        for name, (_, check) in RULES.items()
        for msg in check(r.typ, r.inputs)
    ]
    assert found == []
