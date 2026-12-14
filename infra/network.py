"""VPC: public subnets hold only the ALB and NAT; everything else is private.

Security groups reference EACH OTHER rather than CIDR ranges:
    internet --443/80--> alb_sg --8000--> task_sg --5432--> db_sg
so "who can reach the database" is answered by identity (membership in task_sg), not by
an IP range that silently grows when someone adds a subnet.
"""

import ipaddress
from dataclasses import dataclass

import pulumi
import pulumi_aws as aws

from config import StackConfig


@dataclass
class Network:
    vpc: aws.ec2.Vpc
    public_subnet_ids: list[pulumi.Output[str]]
    private_subnet_ids: list[pulumi.Output[str]]
    alb_sg: aws.ec2.SecurityGroup
    task_sg: aws.ec2.SecurityGroup
    db_sg: aws.ec2.SecurityGroup


def build(cfg: StackConfig) -> Network:
    tags = cfg.tags
    azs = aws.get_availability_zones(state="available").names[: cfg.az_count]
    # /16 -> /20s: first N public, next N private.
    subnets = list(ipaddress.ip_network(cfg.vpc_cidr).subnets(new_prefix=20))

    vpc = aws.ec2.Vpc(
        f"{cfg.name}-vpc",
        cidr_block=cfg.vpc_cidr,
        enable_dns_hostnames=True,
        enable_dns_support=True,
        tags={**tags, "Name": f"{cfg.name}-vpc"},
    )
    igw = aws.ec2.InternetGateway(f"{cfg.name}-igw", vpc_id=vpc.id, tags=tags)

    public_rt = aws.ec2.RouteTable(
        f"{cfg.name}-public-rt",
        vpc_id=vpc.id,
        routes=[{"cidr_block": "0.0.0.0/0", "gateway_id": igw.id}],
        tags=tags,
    )

    public_ids, private_ids, nats = [], [], []
    for i, az in enumerate(azs):
        pub = aws.ec2.Subnet(
            f"{cfg.name}-public-{i}",
            vpc_id=vpc.id,
            cidr_block=str(subnets[i]),
            availability_zone=az,
            map_public_ip_on_launch=False,  # nothing in here should get a public IP implicitly
            tags={**tags, "Name": f"{cfg.name}-public-{az}", "tier": "public"},
        )
        aws.ec2.RouteTableAssociation(
            f"{cfg.name}-public-rta-{i}", subnet_id=pub.id, route_table_id=public_rt.id
        )
        public_ids.append(pub.id)
        if i < cfg.nat_gateways:
            eip = aws.ec2.Eip(f"{cfg.name}-nat-eip-{i}", domain="vpc", tags=tags)
            nats.append(
                aws.ec2.NatGateway(
                    f"{cfg.name}-nat-{i}", subnet_id=pub.id, allocation_id=eip.id, tags=tags
                )
            )

    for i, az in enumerate(azs):
        priv = aws.ec2.Subnet(
            f"{cfg.name}-private-{i}",
            vpc_id=vpc.id,
            cidr_block=str(subnets[cfg.az_count + i]),
            availability_zone=az,
            tags={**tags, "Name": f"{cfg.name}-private-{az}", "tier": "private"},
        )
        nat = nats[i % len(nats)]  # per-AZ NAT in prod; shared in dev
        rt = aws.ec2.RouteTable(
            f"{cfg.name}-private-rt-{i}",
            vpc_id=vpc.id,
            routes=[{"cidr_block": "0.0.0.0/0", "nat_gateway_id": nat.id}],
            tags=tags,
        )
        aws.ec2.RouteTableAssociation(
            f"{cfg.name}-private-rta-{i}", subnet_id=priv.id, route_table_id=rt.id
        )
        private_ids.append(priv.id)

    # --- Security groups. Rules are separate resources so they can reference each other.
    alb_sg = aws.ec2.SecurityGroup(
        f"{cfg.name}-alb-sg",
        vpc_id=vpc.id,
        description="ALB: public HTTPS/HTTP in",
        # The policy pack allows internet ingress ONLY on SGs carrying this tag.
        tags={**tags, "role": "public-alb"},
    )
    task_sg = aws.ec2.SecurityGroup(
        f"{cfg.name}-task-sg", vpc_id=vpc.id, description="ECS tasks: only from ALB", tags=tags
    )
    db_sg = aws.ec2.SecurityGroup(
        f"{cfg.name}-db-sg", vpc_id=vpc.id, description="RDS: only from ECS tasks", tags=tags
    )

    # The ONE deliberate 0.0.0.0/0 ingress: a public load balancer must accept the internet.
    # The CrossGuard policy allows this only on SGs tagged role=public-alb, ports 80/443.
    for port in (80, 443):
        aws.vpc.SecurityGroupIngressRule(
            f"{cfg.name}-alb-in-{port}",
            security_group_id=alb_sg.id,
            ip_protocol="tcp",
            from_port=port,
            to_port=port,
            cidr_ipv4="0.0.0.0/0",
            description="public load balancer",
        )
    aws.vpc.SecurityGroupEgressRule(
        f"{cfg.name}-alb-out-tasks",
        security_group_id=alb_sg.id,
        ip_protocol="tcp",
        from_port=8000,
        to_port=8000,
        referenced_security_group_id=task_sg.id,
    )
    aws.vpc.SecurityGroupIngressRule(
        f"{cfg.name}-task-in-alb",
        security_group_id=task_sg.id,
        ip_protocol="tcp",
        from_port=8000,
        to_port=8000,
        referenced_security_group_id=alb_sg.id,
    )
    aws.vpc.SecurityGroupEgressRule(
        f"{cfg.name}-task-out-db",
        security_group_id=task_sg.id,
        ip_protocol="tcp",
        from_port=5432,
        to_port=5432,
        referenced_security_group_id=db_sg.id,
    )
    # Tasks need HTTPS out (ECR pulls, Secrets Manager, CloudWatch) via NAT.
    # TODO(roadmap): VPC endpoints for those, then drop this rule.
    aws.vpc.SecurityGroupEgressRule(
        f"{cfg.name}-task-out-https",
        security_group_id=task_sg.id,
        ip_protocol="tcp",
        from_port=443,
        to_port=443,
        cidr_ipv4="0.0.0.0/0",
        description="AWS APIs via NAT",
    )
    aws.vpc.SecurityGroupIngressRule(
        f"{cfg.name}-db-in-tasks",
        security_group_id=db_sg.id,
        ip_protocol="tcp",
        from_port=5432,
        to_port=5432,
        referenced_security_group_id=task_sg.id,
    )
    # db_sg has NO egress rules and NO other ingress.

    pulumi.export("vpc_id", vpc.id)
    return Network(vpc, public_ids, private_ids, alb_sg, task_sg, db_sg)
