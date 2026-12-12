"""Owner-scoped account requests; fulfillment is performed by the guarded durable worker."""

from hashlib import sha256

import re
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from app.models.account_lifecycle import AccountCommandReceipt
from app.services.import_lock import lock_import_owner
from sqlalchemy.orm import Session

from app.models.account_lifecycle import AccountRequest, RevokedAccessToken


def revoke_access_token(db: Session, *, user_id: int, token: str) -> None:
    digest = sha256(token.encode()).hexdigest()
    if db.get(RevokedAccessToken, digest) is not None:
        return
    db.add(RevokedAccessToken(token_digest=digest, user_id=user_id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if db.get(RevokedAccessToken, digest) is None:
            raise


def _receipt(db, user_id, key, operation):
    if key is None:
        return None
    if not re.fullmatch(r'[A-Za-z0-9:_-]{1,128}', key):
        raise HTTPException(422, 'Invalid Idempotency-Key')
    row = db.query(AccountCommandReceipt).filter_by(user_id=user_id, command_key=key).one_or_none()
    if row is not None and row.operation != operation:
        raise HTTPException(409, 'Command key already used for another operation')
    return db.get(AccountRequest, row.request_id) if row is not None else None


def _request_account_action(db: Session, *, user_id: int, kind: str, command_key: str | None = None) -> AccountRequest:
    if kind not in {'export', 'delete', 'recovery'}:
        raise HTTPException(422, 'Unknown account action')
    lock_import_owner(db, user_id=user_id)
    operation = 'create:' + kind
    replay = _receipt(db, user_id, command_key, operation)
    if replay is not None:
        return replay
    row = db.query(AccountRequest).filter_by(user_id=user_id, kind=kind).filter(
        AccountRequest.status.in_(("pending", "processing"))
    ).one_or_none()
    if row is None:
        row = AccountRequest(user_id=user_id, kind=kind, status='pending')
        db.add(row)
        db.flush()
    if command_key is not None:
        db.add(AccountCommandReceipt(user_id=user_id, command_key=command_key, operation=operation, request_id=row.id))
    db.commit()
    db.refresh(row)
    return row


def request_account_action(db: Session, *, user_id: int, kind: str, command_key: str | None = None) -> AccountRequest:
    try:
        return _request_account_action(db, user_id=user_id, kind=kind, command_key=command_key)
    except IntegrityError:
        # SQLite unit/legacy mode has no row locks. The unique constraints remain
        # authoritative; retry once to read the winning request/receipt.
        db.rollback()
        return _request_account_action(db, user_id=user_id, kind=kind, command_key=command_key)


def retry_account_action(db, *, user_id, request_id, command_key):
    lock_import_owner(db, user_id=user_id)
    operation = 'retry:' + str(request_id)
    replay = _receipt(db, user_id, command_key, operation)
    if replay is not None:
        return replay
    row = db.query(AccountRequest).filter_by(user_id=user_id, id=request_id).with_for_update().one_or_none()
    if row is None:
        raise HTTPException(404, 'Request not found')
    if row.status != 'failed' or row.kind == 'recovery':
        raise HTTPException(409, 'Only failed export or deletion requests can be retried')
    if db.query(AccountRequest).filter(AccountRequest.user_id == user_id, AccountRequest.kind == row.kind,
                                      AccountRequest.status.in_(('pending', 'processing'))).first():
        raise HTTPException(409, 'Another request is active')
    row.status, row.reason, row.finished_at, row.attempts = 'pending', None, None, 0
    row.lease_token = row.lease_expires_at = row.available_at = None
    db.add(AccountCommandReceipt(user_id=user_id, command_key=command_key, operation=operation, request_id=row.id))
    db.commit()
    db.refresh(row)
    return row


def list_account_requests(db: Session, *, user_id: int) -> list[AccountRequest]:
    return db.query(AccountRequest).filter_by(user_id=user_id).order_by(AccountRequest.id).all()
