"""Bounded private account effects, lease fencing and restore reconciliation.

No network provider is called here. Real-provider activation remains gated.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import io
import json
from uuid import uuid4
import zipfile

from fastapi import HTTPException
from sqlalchemy import and_, delete, exists, func, inspect, or_, select, update

from app.core.config import settings
from app.db.database import Base, SessionLocal
from app.models.account_lifecycle import AccountAudit, AccountErasure, AccountExport, AccountRequest
from app.models.user import User
from app.services.account_barrier import account_barrier, subject_digest
from app.services.import_lock import _database_budgets

# An added table must get an explicit policy before any effect can succeed.
DIRECT = {
    'portfolios', 'source_objects', 'source_blobs', 'portfolio_revisions',
    'import_commands', 'durable_jobs', 'job_stages', 'job_outbox',
    'job_observations', 'market_observations', 'watchlist', 'broker_connections',
    'account_requests', 'revoked_access_tokens', 'account_command_receipts',
    'account_exports', 'account_erasures', 'account_audit',
}
INDIRECT = {'holdings': ('portfolio_id', 'portfolios'),
            'snapshots': ('portfolio_id', 'portfolios'),
            'snapshot_holdings': ('snapshot_id', 'snapshots'),
            'portfolio_history': ('portfolio_id', 'portfolios'),
            'holding_revisions': ('revision_id', 'portfolio_revisions')}
EXCLUDED_EXPORT = {'revoked_access_tokens', 'account_command_receipts', 'account_exports'}
SECRET_COLUMNS = {'lease_token', 'token_digest', 'command_key', 'idempotency_key'}
DELETE_ORDER = (
    'account_exports', 'account_command_receipts', 'revoked_access_tokens',
    'market_observations', 'job_observations', 'job_outbox', 'job_stages', 'durable_jobs',
    'import_commands', 'holding_revisions', 'snapshot_holdings', 'snapshots',
    'portfolio_history', 'holdings', 'broker_connections', 'portfolio_revisions',
    'source_objects', 'source_blobs', 'watchlist', 'portfolios',
)


def utcnow():
    return datetime.now(timezone.utc)


class AccountEffectError(Exception):
    pass


def policy_scopes(db, user_id):
    tables = Base.metadata.tables
    expected = DIRECT | set(INDIRECT) | {'users', 'benchmark_history'}
    if set(inspect(db.connection()).get_table_names()) - {'alembic_version'} != expected:
        raise AccountEffectError('schema_policy_missing')
    scopes = {name: tables[name].c.user_id == user_id for name in DIRECT}
    scopes['users'] = tables['users'].c.id == user_id
    for name, (column, parent) in INDIRECT.items():
        scopes[name] = tables[name].c[column].in_(select(tables[parent].c.id).where(scopes[parent]))
    # Legacy broker/import rows can still be attributed through their portfolio.
    for name in ('broker_connections', 'import_commands'):
        table = tables[name]
        scopes[name] = or_(scopes[name], table.c.portfolio_id.in_(
            select(tables['portfolios'].c.id).where(scopes['portfolios'])))
    # Fail closed on denormalized ownership corruption in either direction.
    # This prevents a cascading delete or export from crossing an owner boundary.
    for name, scope in scopes.items():
        table = tables[name]
        if name in {'broker_connections', 'import_commands'}:
            bad_owner = and_(scope, table.c.user_id.is_not(None), table.c.user_id != user_id)
            if db.scalar(select(exists().where(bad_owner))):
                raise AccountEffectError('ownership_mismatch')
        for foreign in table.foreign_keys:
            parent = foreign.column.table
            if parent.name == 'users' or parent.name not in scopes:
                continue
            owned_parent = table.c[foreign.parent.name].in_(
                select(foreign.column).where(scopes[parent.name]))
            nonnull = table.c[foreign.parent.name].is_not(None)
            mismatch = or_(and_(scope, nonnull, ~owned_parent), and_(~scope, owned_parent))
            if db.scalar(select(exists().where(mismatch))):
                raise AccountEffectError('ownership_mismatch')
    # Source-object keys are logical references, not SQL foreign keys.
    sources, blobs = tables['source_objects'], tables['source_blobs']
    keys = select(blobs.c.storage_key).where(scopes['source_blobs'])
    foreign_keys = select(sources.c.storage_key).where(~scopes['source_objects'])
    if db.scalar(select(exists().where(and_(scopes['source_objects'], sources.c.storage_key.is_not(None),
                                           ~sources.c.storage_key.in_(keys))))) or db.scalar(
        select(exists().where(and_(scopes['source_blobs'], blobs.c.storage_key.in_(foreign_keys))))):
        raise AccountEffectError('ownership_mismatch')
    return scopes


def _json_default(value):
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError('Unsupported export value')


def build_export(db, user_id, request_id):
    scopes = policy_scopes(db, user_id)
    buffer = io.BytesIO()
    raw_size = rows = 0
    counts, sources = {}, []

    def bounded(data):
        nonlocal raw_size
        raw_size += len(data)
        if raw_size > settings.ACCOUNT_EXPORT_MAX_BYTES:
            raise AccountEffectError('export_too_large')
        return data

    def encoded(value):
        return bounded((json.dumps(value, default=_json_default, allow_nan=False,
                                   ensure_ascii=True, sort_keys=True) + '\n').encode())

    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(scopes):
            if name in EXCLUDED_EXPORT:
                counts[name] = {'policy': 'credential_or_nested_artifact_excluded'}
                continue
            table = Base.metadata.tables[name]
            columns = [c for c in table.columns if c.name not in SECRET_COLUMNS and c.name != 'content']
            counts[name] = 0
            with archive.open('tables/' + name + '.jsonl', 'w') as stream:
                for row in db.execute(select(*columns).where(scopes[name]).execution_options(yield_per=100)).mappings():
                    rows += 1
                    if rows > settings.ACCOUNT_EXPORT_MAX_ROWS:
                        raise AccountEffectError('export_too_large')
                    stream.write(encoded(dict(row)))
                    counts[name] += 1
        blobs = Base.metadata.tables['source_blobs']
        source_size = db.scalar(select(func.coalesce(func.sum(func.length(blobs.c.content)), 0)).where(scopes['source_blobs']))
        if raw_size + source_size > settings.ACCOUNT_EXPORT_MAX_BYTES:
            raise AccountEffectError('export_too_large')
        for index, row in enumerate(db.execute(select(blobs).where(scopes['source_blobs']).order_by(
                blobs.c.storage_key).execution_options(yield_per=1)), 1):
            data = bounded(bytes(row.content))
            path = 'sources/' + str(index) + '.bin'
            archive.writestr(path, data)
            sources.append({'storage_key': row.storage_key, 'path': path, 'bytes': len(data),
                            'sha256': sha256(data).hexdigest()})
        archive.writestr('manifest.json', encoded({'version': 1, 'user_id': user_id, 'request_id': request_id,
            'tables': counts, 'sources': sources, 'shared_excluded': ['benchmark_history'],
            'limits': {'bytes': settings.ACCOUNT_EXPORT_MAX_BYTES, 'rows': settings.ACCOUNT_EXPORT_MAX_ROWS}}))
    content = buffer.getvalue()
    if len(content) > settings.ACCOUNT_EXPORT_MAX_BYTES:
        raise AccountEffectError('export_too_large')
    return AccountExport(user_id=user_id, request_id=request_id, content=content,
                         sha256_digest=sha256(content).hexdigest(), byte_size=len(content),
                         expires_at=utcnow() + timedelta(hours=24))


def erase_owned_data(db, user, *, at=None):
    scopes = policy_scopes(db, user.id)
    # Break the only circular parent reference before deleting revisions.
    portfolios = Base.metadata.tables['portfolios']
    db.execute(update(portfolios).where(scopes['portfolios']).values(active_revision_id=None))
    # Derived scopes must be consumed before their parent is deleted.
    for name in DELETE_ORDER:
        db.execute(delete(Base.metadata.tables[name]).where(scopes[name]))
    db.execute(delete(AccountAudit).where(AccountAudit.user_id == user.id))
    user.is_disabled = True
    user.email = None
    user.created_at = None
    digest = subject_digest(user.supabase_user_id)
    if db.get(AccountErasure, digest) is None:
        db.add(AccountErasure(subject_digest=digest, user_id=user.id, erased_at=at or utcnow()))
    db.execute(update(AccountRequest).where(AccountRequest.user_id == user.id,
        AccountRequest.status.in_(('pending', 'processing'))).values(
            status='failed', reason='account_erased', lease_token=None, lease_expires_at=None, finished_at=utcnow()))
    db.flush()


def download_export(db, *, user_id, request_id):
    row = db.query(AccountExport).filter_by(user_id=user_id, request_id=request_id).one_or_none()
    if row is None:
        request = db.query(AccountRequest).filter_by(user_id=user_id, id=request_id, kind='export').one_or_none()
        if request is not None and request.status == 'complete':
            raise HTTPException(410, 'Export expired; request a new export')
        raise HTTPException(404, 'Export not found')
    expiry = row.expires_at.replace(tzinfo=timezone.utc) if row.expires_at.tzinfo is None else row.expires_at
    if expiry <= utcnow():
        raise HTTPException(410, 'Export expired; request a new export')
    return row


class AccountProcessor:
    def __init__(self, *, db_factory=SessionLocal, enabled=None, before_commit=None):
        self.db_factory = db_factory
        self.enabled = settings.ACCOUNT_FULFILLMENT_ENABLED if enabled is None else enabled
        self.before_commit = before_commit  # in-process test seam; no public injection control
        if self.enabled and settings.APP_ENV not in {'development', 'test'}:
            raise ValueError('Account fulfillment is local only')

    def claim(self, db):
        _database_budgets(db)
        now = utcnow()
        db.execute(delete(AccountExport).where(AccountExport.expires_at <= now))
        # Freeze and lock the eligible batch before touching children. Reusing an
        # unlocked subquery in each DELETE can remove a request that was retried
        # while a collector waited for its row lock (READ COMMITTED snapshots).
        old = list(db.scalars(select(AccountRequest.id).where(
            AccountRequest.status.in_(('complete', 'failed')),
            AccountRequest.finished_at < now - timedelta(days=30)
        ).order_by(AccountRequest.id).with_for_update(skip_locked=True).limit(100)))
        if old:
            from app.models.account_lifecycle import AccountCommandReceipt
            for model in (AccountAudit, AccountExport, AccountCommandReceipt):
                db.execute(delete(model).where(model.request_id.in_(old)))
            db.execute(delete(AccountRequest).where(AccountRequest.id.in_(old)))
        row = db.scalar(select(AccountRequest).where(or_(
            and_(AccountRequest.status == 'pending', or_(AccountRequest.available_at.is_(None), AccountRequest.available_at <= now)),
            and_(AccountRequest.status == 'processing', AccountRequest.lease_expires_at <= now)
        )).order_by(AccountRequest.id).with_for_update(skip_locked=True).limit(1))
        if row is None:
            return None
        if row.attempts >= settings.ACCOUNT_MAX_ATTEMPTS:
            row.status, row.reason, row.finished_at = 'failed', 'attempts_exhausted', now
            row.lease_token = row.lease_expires_at = None
            db.add(AccountAudit(user_id=row.user_id, request_id=row.id, event='attempts_exhausted'))
            return ('exhausted', row.id)
        row.status, row.lease_token = 'processing', uuid4().hex
        row.attempts += 1
        row.lease_expires_at = now + timedelta(seconds=settings.ACCOUNT_LEASE_SECONDS)
        return row.id, row.lease_token

    def process(self, db, lease):
        rid, token = lease
        # Read subject before acquiring barriers; revalidate all identity under locks.
        candidate = db.get(AccountRequest, rid)
        if candidate is None:
            return False
        user = db.get(User, candidate.user_id)
        if user is None:
            return False
        # Exports must also wait for authenticated legacy writes that use the
        # subject barrier without the core portfolio owner-row lock.
        account_barrier(db, user.supabase_user_id, exclusive=candidate.kind in {'export', 'delete'})
        _database_budgets(db)
        user = db.scalar(select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True))
        row = db.scalar(select(AccountRequest).where(AccountRequest.id == rid).with_for_update().execution_options(populate_existing=True))
        if row is None or row.status != 'processing' or row.lease_token != token:
            return False
        expires = row.lease_expires_at
        if expires is None or (expires.replace(tzinfo=timezone.utc) if expires.tzinfo is None else expires) <= utcnow():
            return False
        if user.is_disabled:
            raise AccountEffectError('account_erased')
        if row.kind == 'export':
            db.add(build_export(db, user.id, row.id))
        elif row.kind == 'delete':
            erase_owned_data(db, user)
        else:
            raise AccountEffectError('provider_required')
        row.status, row.reason, row.finished_at = 'complete', None, utcnow()
        row.lease_token = row.lease_expires_at = None
        db.add(AccountAudit(user_id=user.id, request_id=row.id, event=row.kind + '_complete'))
        db.flush()
        if self.before_commit:
            self.before_commit(db, row)
        return True

    def once(self):
        if not self.enabled:
            return False
        with self.db_factory.begin() as db:
            lease = self.claim(db)
        if lease is None:
            return False
        if lease[0] == 'exhausted':
            return True
        try:
            with self.db_factory.begin() as db:
                self.process(db, lease)
        except Exception as error:
            reason = str(error) if isinstance(error, AccountEffectError) else 'effect_failed'
            # Safe reason allowlist; no raw exception or customer data reaches logs/API.
            if reason not in {'schema_policy_missing', 'ownership_mismatch', 'export_too_large', 'provider_required', 'account_erased'}:
                reason = 'effect_failed'
            with self.db_factory.begin() as db:
                row = db.scalar(select(AccountRequest).where(AccountRequest.id == lease[0]).with_for_update())
                if row is not None and row.status == 'processing' and row.lease_token == lease[1]:
                    row.status, row.reason, row.finished_at = 'failed', reason, utcnow()
                    row.lease_token = row.lease_expires_at = None
                    db.add(AccountAudit(user_id=row.user_id, request_id=row.id, event='failed'))
        return True


def reconcile_erasures(db, ledger):
    """Quarantine-only restore helper. Caller must never expose an unreconciled DB."""
    if not settings.ACCOUNT_FULFILLMENT_ENABLED:
        raise ValueError('Restore reconciliation requires guarded account fulfillment')
    for user in db.scalars(select(User).order_by(User.id)).all():
        digest = subject_digest(user.supabase_user_id)
        if digest in ledger:
            account_barrier(db, user.supabase_user_id, exclusive=True)
            db.refresh(user, with_for_update=True)
            erase_owned_data(db, user, at=datetime.fromisoformat(ledger[digest]))
