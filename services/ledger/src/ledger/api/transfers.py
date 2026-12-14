"""POST /transfers -- sync (one DB transaction) or async (Temporal saga), chosen by flag."""

import logging
import uuid

from fastapi import APIRouter, Header, HTTPException, Response, status
from fastapi.concurrency import run_in_threadpool
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

from ledger import flags
from ledger.config import get_settings
from ledger.db import SessionDep, get_sessionmaker
from ledger.metrics import TRANSFERS
from ledger.models import Transfer
from ledger.schemas import TransferCreate, TransferOut
from ledger.service import (
    AccountNotActive,
    AccountNotFound,
    IdempotencyConflict,
    InsufficientFunds,
    InvalidTransfer,
    TransferRequest,
    execute_sync_transfer,
    get_or_create_transfer,
)
from ledger.temporal_client import get_temporal_client
from ledger.workflows.transfer import TransferWorkflow

log = logging.getLogger(__name__)
router = APIRouter(prefix="/transfers", tags=["transfers"])


def _workflow_id(transfer_id: uuid.UUID) -> str:
    # Deterministic ID = second idempotency layer: Temporal refuses a duplicate start.
    return f"transfer-{transfer_id}"


def _create(req: TransferRequest) -> tuple[TransferOut, bool]:
    """Runs in a worker thread (sync DB code).

    Serializes inside the session: DB-generated columns (updated_at) are expired on
    commit and can't be loaded once the session is closed.
    """
    with get_sessionmaker()() as session:
        if flags.is_enabled(session, flags.ASYNC_TRANSFERS):
            transfer, created = get_or_create_transfer(session, req, mode="async")
            session.commit()
        else:
            transfer, created = execute_sync_transfer(session, req)
        session.refresh(transfer)
        return TransferOut.model_validate(transfer), created


@router.post("", response_model=TransferOut)
async def create_transfer(
    body: TransferCreate,
    response: Response,
    idempotency_key: str = Header(min_length=1, max_length=200),
) -> TransferOut:
    req = TransferRequest(
        idempotency_key=idempotency_key,
        source_account_id=body.source_account_id,
        destination_account_id=body.destination_account_id,
        amount_cents=body.amount_cents,
    )
    try:
        transfer, created = await run_in_threadpool(_create, req)
    except (IdempotencyConflict, InvalidTransfer) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except AccountNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except (InsufficientFunds, AccountNotActive) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    if transfer.mode == "async" and transfer.status == "pending":
        # Also runs on a *replay* of a pending transfer: if the first request committed the
        # row but crashed before starting the workflow, the client's retry heals it.
        # (The fully robust fix is a transactional outbox -- see docs/ROADMAP.md.)
        await _start_workflow(transfer.id)

    if not created:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotency-Replayed"] = "true"
    elif transfer.mode == "async":
        response.status_code = status.HTTP_202_ACCEPTED
    else:
        response.status_code = status.HTTP_201_CREATED

    if created:
        TRANSFERS.labels(mode=transfer.mode, status=transfer.status).inc()
        log.info(
            "transfer created",
            extra={
                "transfer_id": str(transfer.id),
                "mode": transfer.mode,
                "transfer_status": transfer.status,
            },
        )
    return transfer


async def _start_workflow(transfer_id: uuid.UUID) -> None:
    try:
        client = await get_temporal_client()
        await client.start_workflow(
            TransferWorkflow.run,
            str(transfer_id),
            id=_workflow_id(transfer_id),
            task_queue=get_settings().temporal_task_queue,
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
        )
    except WorkflowAlreadyStartedError:
        pass  # already running/finished: exactly what idempotency wants
    except Exception as exc:
        log.exception("failed to start transfer workflow", extra={"transfer_id": str(transfer_id)})
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "transfer accepted but workflow not started; retry with the same Idempotency-Key",
        ) from exc


@router.get("/{transfer_id}", response_model=TransferOut)
def get_transfer(transfer_id: uuid.UUID, session: SessionDep) -> Transfer:
    transfer = session.get(Transfer, transfer_id)
    if transfer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "transfer not found")
    return transfer
