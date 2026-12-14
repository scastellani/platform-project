"""Money-movement saga: debit -> credit, with compensation (refund) if the credit fails.

Workflow code must be deterministic (Temporal replays it from history after a crash),
so it does no I/O itself: all side effects live in activities, referenced here by name
so this module never imports the DB layer into the workflow sandbox.

Failure semantics:
  * Transient errors (DB blip, worker crash): activities retry; legs are idempotent, so
    a retry after a partial success never double-applies.
  * Business errors (insufficient funds, frozen account) are non-retryable:
      - debit fails  -> nothing moved; transfer marked failed.
      - credit fails -> money already left the source; run the refund compensation,
                        which retries forever because it MUST eventually succeed.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

NON_RETRYABLE = ["AccountNotFound", "AccountNotActive", "InsufficientFunds"]

LEG_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
    maximum_attempts=10,
    non_retryable_error_types=NON_RETRYABLE,
)
# Compensation: unlimited attempts. Giving up on a refund would lose customer money.
COMPENSATION_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    maximum_interval=timedelta(minutes=1),
    maximum_attempts=0,
)
TIMEOUT = timedelta(seconds=30)


def _reason(err: ActivityError) -> str:
    cause = err.cause
    return f"{getattr(cause, 'type', None) or 'error'}: {getattr(cause, 'message', str(cause))}"


@workflow.defn(name="TransferWorkflow")
class TransferWorkflow:
    @workflow.run
    async def run(self, transfer_id: str) -> str:
        try:
            await workflow.execute_activity(
                "debit_leg", transfer_id, start_to_close_timeout=TIMEOUT, retry_policy=LEG_RETRY
            )
        except ActivityError as err:
            await self._finish(transfer_id, "failed", _reason(err))
            return "failed"

        try:
            await workflow.execute_activity(
                "credit_leg", transfer_id, start_to_close_timeout=TIMEOUT, retry_policy=LEG_RETRY
            )
        except ActivityError as err:
            workflow.logger.warning(
                "credit failed, compensating", extra={"transfer_id": transfer_id}
            )
            await workflow.execute_activity(
                "refund_leg",
                transfer_id,
                start_to_close_timeout=TIMEOUT,
                retry_policy=COMPENSATION_RETRY,
            )
            await self._finish(transfer_id, "compensated", _reason(err))
            return "compensated"

        await self._finish(transfer_id, "completed", None)
        return "completed"

    async def _finish(self, transfer_id: str, status: str, reason: str | None) -> None:
        await workflow.execute_activity(
            "mark_transfer_status",
            args=[transfer_id, status, reason],
            start_to_close_timeout=TIMEOUT,
            retry_policy=COMPENSATION_RETRY,
        )
