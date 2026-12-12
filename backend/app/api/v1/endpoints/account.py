"""Account lifecycle request boundary; no external fulfillment is implied."""

from datetime import datetime
from typing import Literal

from fastapi.responses import Response

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict

from app.core.auth import _extract_bearer_token, get_current_user
from app.core.dependencies import DbSession
from app.models.user import User
from app.services.account_service import (
    retry_account_action,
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
    attempts: int
    reason: str | None
    finished_at: datetime | None


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(db: DbSession, user: User = Depends(get_current_user), authorization: str | None = Header(None)):
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    revoke_access_token(db, user_id=user.id, token=_extract_bearer_token(authorization))


@router.post("/requests/{kind}", response_model=AccountRequestResponse, status_code=202)
def create_request(kind: Literal["export", "delete", "recovery"], db: DbSession,
                   user: User = Depends(get_current_user),
                   idempotency_key: str | None = Header(None, alias='Idempotency-Key')):
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return request_account_action(db, user_id=user.id, kind=kind, command_key=idempotency_key)


@router.get("/requests", response_model=list[AccountRequestResponse])
def get_requests(db: DbSession, user: User = Depends(get_current_user)):
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return list_account_requests(db, user_id=user.id)


@router.get('/capabilities')
def capabilities(user: User = Depends(get_current_user)) -> dict[str, bool]:
    from app.core.config import settings
    if user is None:
        raise HTTPException(401, 'Authentication required')
    return {'fulfillment_enabled': settings.ACCOUNT_FULFILLMENT_ENABLED, 'recovery_available': False}


@router.post('/requests/{request_id}/retry', response_model=AccountRequestResponse, status_code=202)
def retry_request(request_id: int, db: DbSession, user: User = Depends(get_current_user),
                  idempotency_key: str = Header(..., alias='Idempotency-Key')):
    if user is None:
        raise HTTPException(401, 'Authentication required')
    return retry_account_action(db, user_id=user.id, request_id=request_id, command_key=idempotency_key)


@router.get('/requests/{request_id}/download', response_class=Response)
def download(request_id: int, db: DbSession, user: User = Depends(get_current_user)):
    from app.services.account_fulfillment import download_export
    if user is None:
        raise HTTPException(401, 'Authentication required')
    artifact = download_export(db, user_id=user.id, request_id=request_id)
    return Response(content=artifact.content, media_type='application/zip', headers={
        'Cache-Control': 'private, no-store', 'Pragma': 'no-cache',
        'Content-Disposition': 'attachment; filename="account-export.zip"',
        'X-Content-Type-Options': 'nosniff',
    })
