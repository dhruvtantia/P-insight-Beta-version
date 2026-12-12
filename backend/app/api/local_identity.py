"""Explicitly guarded synthetic browser sign-in, outside the private API gate."""

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from typing import Literal

from app.core.auth import create_local_browser_session

router = APIRouter(prefix='/local', tags=['Local synthetic identity'])


class LocalSessionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account: Literal['first', 'second']


class LocalSessionResponse(BaseModel):
    access_token: str
    expires_at: int
    user_id: str
    email: str


@router.post('/session', response_model=LocalSessionResponse)
def local_session(body: LocalSessionRequest):
    return create_local_browser_session(body.account)
