"""Account lifecycle request boundary; no external fulfillment is implied."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict

from app.core.auth import _extract_bearer_token, get_current_user
from app.core.dependencies import DbSession
from app.models.user import User
from app.services.account_service import (
    list_account_requests,
    request_account_action,
    revoke_access_token,
)

router = APIRouter(prefix="/account", tags=["Account"])


class SessionUserResponse(BaseModel):
    id: str
    email: str | None


@router.get('/session', response_model=SessionUserResponse)
def current_session(user: User = Depends(get_current_user)):
    if user is None:
        raise HTTPException(status_code=401, detail='Authentication required')
    return SessionUserResponse(id=user.supabase_user_id, email=user.email)


class AccountRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: Literal["export", "delete", "recovery"]
    status: Literal["pending", "processing", "complete", "failed"]
    created_at: datetime


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(db: DbSession, user: User = Depends(get_current_user), authorization: str | None = Header(None)):
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    revoke_access_token(db, user_id=user.id, token=_extract_bearer_token(authorization))


@router.post("/requests/{kind}", response_model=AccountRequestResponse, status_code=202)
def create_request(kind: Literal["export", "delete", "recovery"], db: DbSession,
                   user: User = Depends(get_current_user)):
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return request_account_action(db, user_id=user.id, kind=kind)


@router.get("/requests", response_model=list[AccountRequestResponse])
def get_requests(db: DbSession, user: User = Depends(get_current_user)):
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return list_account_requests(db, user_id=user.id)
