import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    # Demo convenience: funded by a real ledger transfer from the system account.
    opening_balance_cents: int = Field(default=0, ge=0)


class AccountUpdate(BaseModel):
    status: Literal["active", "frozen"]


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    currency: str
    balance_cents: int
    status: str
    created_at: datetime


class TransferCreate(BaseModel):
    source_account_id: uuid.UUID
    destination_account_id: uuid.UUID
    amount_cents: int = Field(gt=0)


class TransferOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    idempotency_key: str
    source_account_id: uuid.UUID
    destination_account_id: uuid.UUID
    amount_cents: int
    mode: str
    status: str
    failure_reason: str | None
    created_at: datetime
    updated_at: datetime


class FlagUpdate(BaseModel):
    enabled: bool
