import uuid

from fastapi import APIRouter, HTTPException, status

from ledger.db import SessionDep
from ledger.models import Account
from ledger.schemas import AccountCreate, AccountOut, AccountUpdate
from ledger.service import fund_from_system

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.post("", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
def create_account(body: AccountCreate, session: SessionDep) -> Account:
    account = Account(name=body.name, currency=body.currency, balance_cents=0)
    session.add(account)
    session.commit()
    if body.opening_balance_cents:
        fund_from_system(session, account.id, body.opening_balance_cents)
    session.refresh(account)
    return account


@router.get("/{account_id}", response_model=AccountOut)
def get_account(account_id: uuid.UUID, session: SessionDep) -> Account:
    account = session.get(Account, account_id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "account not found")
    return account


@router.patch("/{account_id}", response_model=AccountOut)
def update_account(account_id: uuid.UUID, body: AccountUpdate, session: SessionDep) -> Account:
    account = session.get(Account, account_id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "account not found")
    account.status = body.status
    session.commit()
    session.refresh(account)
    return account
