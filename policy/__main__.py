"""CrossGuard policy pack: `pulumi preview --policy-pack ../policy` (run from infra/).

Every policy is MANDATORY: a violation fails the preview, so it fails the PR check.
"""

from pulumi_policy import EnforcementLevel, PolicyPack, ResourceValidationPolicy

from rules import RULES


def _policy(name: str, description: str, check) -> ResourceValidationPolicy:
    def validate(args, report_violation) -> None:
        for message in check(args.resource_type, args.props):
            report_violation(message)

    return ResourceValidationPolicy(
        name=name,
        description=description,
        enforcement_level=EnforcementLevel.MANDATORY,
        validate=validate,
    )


PolicyPack(
    name="ledger-guardrails",
    enforcement_level=EnforcementLevel.MANDATORY,
    policies=[_policy(name, desc, fn) for name, (desc, fn) in RULES.items()],
)
