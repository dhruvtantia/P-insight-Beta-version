"""Owner-scoped account requests; fulfillment is a separate future worker."""

from hashlib import sha256

from sqlalchemy.exc import IntegrityError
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


def request_account_action(db: Session, *, user_id: int, kind: str) -> AccountRequest:
    row = db.query(AccountRequest).filter_by(user_id=user_id, kind=kind).filter(
        AccountRequest.status.in_(("pending", "processing"))
    ).one_or_none()
    if row is not None:
        return row
    row = AccountRequest(user_id=user_id, kind=kind, status="pending")
    db.add(row)
    try:
        db.commit()
        db.refresh(row)
    except IntegrityError:
        db.rollback()
        row = db.query(AccountRequest).filter_by(user_id=user_id, kind=kind).filter(
            AccountRequest.status.in_(("pending", "processing"))
        ).one_or_none()
        if row is None:
            raise
    return row


def list_account_requests(db: Session, *, user_id: int) -> list[AccountRequest]:
    return db.query(AccountRequest).filter_by(user_id=user_id).order_by(AccountRequest.id).all()
