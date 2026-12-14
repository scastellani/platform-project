"""The saga's control flow, with activities mocked, on Temporal's time-skipping test server.

The test server binary is downloaded on first run; if that's impossible (offline), skip.
"""

import uuid

import pytest
from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from ledger.workflows.transfer import TransferWorkflow


@pytest.fixture
async def env():
    try:
        e = await WorkflowEnvironment.start_time_skipping()
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Temporal test server unavailable: {exc}")
    async with e:
        yield e


def make_activities(
    calls: list[str], fail_on: str | None = None, error_type: str = "AccountNotActive"
):
    def leg(name):
        @activity.defn(name=name)
        async def _leg(transfer_id: str) -> bool:
            calls.append(name)
            if name == fail_on:
                raise ApplicationError("boom", type=error_type, non_retryable=True)
            return True

        return _leg

    @activity.defn(name="mark_transfer_status")
    async def mark(transfer_id: str, status: str, reason: str | None) -> None:
        calls.append(f"status:{status}")

    return [leg("debit_leg"), leg("credit_leg"), leg("refund_leg"), mark]


async def _run(env, acts) -> str:
    async with Worker(env.client, task_queue="t", workflows=[TransferWorkflow], activities=acts):
        return await env.client.execute_workflow(
            TransferWorkflow.run, "tid", id=f"wf-{uuid.uuid4()}", task_queue="t"
        )


async def test_happy_path(env):
    calls: list[str] = []
    assert await _run(env, make_activities(calls)) == "completed"
    assert calls == ["debit_leg", "credit_leg", "status:completed"]


async def test_credit_failure_triggers_compensation(env):
    calls: list[str] = []
    assert await _run(env, make_activities(calls, fail_on="credit_leg")) == "compensated"
    assert calls == ["debit_leg", "credit_leg", "refund_leg", "status:compensated"]


async def test_debit_failure_moves_nothing(env):
    calls: list[str] = []
    result = await _run(
        env, make_activities(calls, fail_on="debit_leg", error_type="InsufficientFunds")
    )
    assert result == "failed"
    assert calls == ["debit_leg", "status:failed"]
