"""Policy logic as plain functions (unit-testable without the Pulumi engine).

Each returns a list of violation messages for one resource. Props use the provider's
camelCase names, which is what CrossGuard passes in.
"""

from collections.abc import Callable, Mapping
from typing import Any

Props = Mapping[str, Any]
INTERNET = {"0.0.0.0/0", "::/0"}


def rds_not_public(rtype: str, props: Props) -> list[str]:
    if rtype == "aws:rds/instance:Instance" and props.get("publiclyAccessible"):
        return ["RDS instances must not be publicly accessible."]
    return []


def rds_encrypted(rtype: str, props: Props) -> list[str]:
    if rtype == "aws:rds/instance:Instance" and not props.get("storageEncrypted"):
        return ["RDS storage must be encrypted at rest."]
    return []


def rds_no_plaintext_password(rtype: str, props: Props) -> list[str]:
    if rtype == "aws:rds/instance:Instance" and props.get("password"):
        return ["Use manageMasterUserPassword (Secrets Manager), not a password in code/config."]
    return []


def no_internet_ingress_except_public_alb(rtype: str, props: Props) -> list[str]:
    """Internet ingress is allowed only on 80/443, only to SGs tagged role=public-alb.

    For the standalone rule resource we can't see the target SG's tags at validation time,
    so we allow 80/443 only; inline-rule SGs are checked against their own tags.
    """
    out: list[str] = []
    if rtype == "aws:vpc/securityGroupIngressRule:SecurityGroupIngressRule":
        if props.get("cidrIpv4") in INTERNET or props.get("cidrIpv6") in INTERNET:
            if (props.get("fromPort"), props.get("toPort")) not in {(80, 80), (443, 443)}:
                out.append(f"Internet ingress only allowed on 80/443, got {props.get('fromPort')}.")
    elif rtype == "aws:ec2/securityGroup:SecurityGroup":
        is_alb = (props.get("tags") or {}).get("role") == "public-alb"
        for rule in props.get("ingress") or []:
            cidrs = set(rule.get("cidrBlocks") or []) | set(rule.get("ipv6CidrBlocks") or [])
            if cidrs & INTERNET and not (is_alb and rule.get("fromPort") in (80, 443)):
                out.append("Internet ingress on a non-ALB security group or non-HTTP(S) port.")
    return out


def s3_no_public_acl(rtype: str, props: Props) -> list[str]:
    if rtype in ("aws:s3/bucketAclV2:BucketAclV2", "aws:s3/bucket:Bucket"):
        if props.get("acl") in ("public-read", "public-read-write"):
            return ["S3 buckets must not have public ACLs."]
    if rtype == "aws:s3/bucketPublicAccessBlock:BucketPublicAccessBlock":
        flags = (
            "blockPublicAcls",
            "blockPublicPolicy",
            "ignorePublicAcls",
            "restrictPublicBuckets",
        )
        if not all(props.get(f) for f in flags):
            return ["S3 public access block must enable all four settings."]
    return []


def ecr_immutable_tags(rtype: str, props: Props) -> list[str]:
    if rtype == "aws:ecr/repository:Repository" and props.get("imageTagMutability") != "IMMUTABLE":
        return ["ECR repositories must use immutable tags (a tag must always mean the same image)."]
    return []


def ecs_tasks_not_public(rtype: str, props: Props) -> list[str]:
    if rtype == "aws:ecs/service:Service":
        if (props.get("networkConfiguration") or {}).get("assignPublicIp"):
            return ["ECS tasks must not get public IPs; put them behind the ALB."]
    return []


RULES: dict[str, tuple[str, Callable[[str, Props], list[str]]]] = {
    "rds-not-public": ("RDS must not be publicly accessible", rds_not_public),
    "rds-encrypted": ("RDS storage must be encrypted", rds_encrypted),
    "rds-no-plaintext-password": ("RDS password must be AWS-managed", rds_no_plaintext_password),
    "no-internet-ingress": (
        "Only the public ALB may accept internet traffic, on 80/443",
        no_internet_ingress_except_public_alb,
    ),
    "s3-no-public-access": ("S3 must not be public", s3_no_public_acl),
    "ecr-immutable-tags": ("ECR tags must be immutable", ecr_immutable_tags),
    "ecs-no-public-ip": ("ECS tasks must be private", ecs_tasks_not_public),
}
