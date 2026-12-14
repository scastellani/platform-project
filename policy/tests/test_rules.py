import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rules import RULES  # noqa: E402

RDS = "aws:rds/instance:Instance"
RULE = "aws:vpc/securityGroupIngressRule:SecurityGroupIngressRule"
SG = "aws:ec2/securityGroup:SecurityGroup"


def violations(rtype, props):
    return [msg for _, (_, fn) in RULES.items() for msg in fn(rtype, props)]


GOOD_RDS = {"publiclyAccessible": False, "storageEncrypted": True, "manageMasterUserPassword": True}


def test_compliant_rds_passes():
    assert violations(RDS, GOOD_RDS) == []


@pytest.mark.parametrize(
    "override",
    [{"publiclyAccessible": True}, {"storageEncrypted": False}, {"password": "hunter2"}],
)
def test_noncompliant_rds_fails(override):
    assert violations(RDS, {**GOOD_RDS, **override})


def test_internet_https_ingress_allowed():
    assert violations(RULE, {"cidrIpv4": "0.0.0.0/0", "fromPort": 443, "toPort": 443}) == []


def test_internet_postgres_ingress_rejected():
    assert violations(RULE, {"cidrIpv4": "0.0.0.0/0", "fromPort": 5432, "toPort": 5432})


def test_internet_ssh_via_ipv6_rejected():
    assert violations(RULE, {"cidrIpv6": "::/0", "fromPort": 22, "toPort": 22})


def test_inline_sg_internet_ingress_only_for_tagged_alb():
    rule = {"ingress": [{"cidrBlocks": ["0.0.0.0/0"], "fromPort": 443, "toPort": 443}]}
    assert violations(SG, {**rule, "tags": {"role": "public-alb"}}) == []
    assert violations(SG, {**rule, "tags": {"role": "app"}})


def test_mutable_ecr_rejected():
    assert violations("aws:ecr/repository:Repository", {"imageTagMutability": "MUTABLE"})


def test_public_ecs_task_rejected():
    props = {"networkConfiguration": {"assignPublicIp": True}}
    assert violations("aws:ecs/service:Service", props)


def test_partial_s3_public_access_block_rejected():
    props = {"blockPublicAcls": True, "blockPublicPolicy": False}
    assert violations("aws:s3/bucketPublicAccessBlock:BucketPublicAccessBlock", props)
