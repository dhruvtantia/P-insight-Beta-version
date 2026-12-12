"""Account effects, ownership, honest recovery and retention contracts."""
import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import Table, Column, Integer, MetaData

from app.db.database import SessionLocal, engine
from app.models.user import User
from app.models.portfolio import Portfolio, Holding
from app.models.source_blob import SourceBlob
from app.models.account_lifecycle import AccountRequest
from app.services.account_service import request_account_action


def owners(db):
    users = [User(supabase_user_id='synthetic-account-' + str(i), email=f'{i}@example.invalid') for i in (1, 2)]
    db.add_all(users)
    db.flush()
    for user in users:
        p = Portfolio(user_id=user.id, name='private-' + str(user.id))
        db.add(p)
        db.flush()
        db.add(Holding(portfolio_id=p.id, ticker='TCS', name='private', quantity=1, average_cost=10))
        db.add(SourceBlob(storage_key='db:' + str(user.id), user_id=user.id, content=b'original-' + str(user.id).encode()))
    db.commit()
    return [u.id for u in users]


def test_real_export_and_atomic_erasure_preserve_other_owner():
    from app.services.account_fulfillment import AccountProcessor
    from app.models.account_lifecycle import AccountExport, AccountErasure
    with SessionLocal() as db:
        first, second = owners(db)
        request_id = request_account_action(db, user_id=first, kind='export', command_key='export-1').id
    processor = AccountProcessor(db_factory=SessionLocal, enabled=True)
    assert processor.once()
    with SessionLocal() as db:
        assert db.get(AccountRequest, request_id).status == 'complete'
        artifact = db.query(AccountExport).filter_by(request_id=request_id).one()
        with zipfile.ZipFile(io.BytesIO(artifact.content)) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            assert manifest['user_id'] == first
            assert archive.read('sources/1.bin') == b'original-1'
            rows = archive.read('tables/users.jsonl').decode()
            assert 'synthetic-account-1' in rows and 'synthetic-account-2' not in rows
            assert 'lease_token' not in archive.read('tables/account_requests.jsonl').decode()
        assert request_account_action(db, user_id=first, kind='export', command_key='export-1').id == request_id
        request_account_action(db, user_id=first, kind='delete', command_key='delete-1')
    assert processor.once()
    with SessionLocal() as db:
        assert db.get(User, first).is_disabled
        assert db.get(User, first).email is None
        assert db.query(AccountExport).count() == 0
        assert db.query(AccountErasure).filter_by(user_id=first).count() == 1
        assert db.query(Portfolio).filter_by(user_id=first).count() == 0
        assert db.query(Portfolio).filter_by(user_id=second).count() == 1
        assert db.query(SourceBlob).filter_by(user_id=second).one().content == b'original-2'
        from app.core.auth import _get_or_create_user, AuthError
        with pytest.raises(AuthError):
            _get_or_create_user(db, 'synthetic-account-1', 'restore@example.invalid')


def test_recovery_is_not_falsely_completed():
    from app.services.account_fulfillment import AccountProcessor
    with SessionLocal() as db:
        first, _ = owners(db)
        rid = request_account_action(db, user_id=first, kind='recovery').id
    assert AccountProcessor(db_factory=SessionLocal, enabled=True).once()
    with SessionLocal() as db:
        row = db.get(AccountRequest, rid)
        assert (row.status, row.reason) == ('failed', 'provider_required')


def test_private_export_expiry_and_collection():
    from app.services.account_fulfillment import AccountProcessor, download_export
    from app.models.account_lifecycle import AccountExport
    from fastapi import HTTPException
    with SessionLocal() as db:
        first, second = owners(db)
        rid = request_account_action(db, user_id=first, kind='export').id
    processor = AccountProcessor(db_factory=SessionLocal, enabled=True)
    processor.once()
    with SessionLocal() as db:
        with pytest.raises(HTTPException) as foreign:
            download_export(db, user_id=second, request_id=rid)
        assert foreign.value.status_code == 404
        row = db.query(AccountExport).one()
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
        with pytest.raises(HTTPException) as expired:
            download_export(db, user_id=first, request_id=rid)
        assert expired.value.status_code == 410
    processor.once()
    with SessionLocal() as db:
        assert db.query(AccountExport).count() == 0


def test_unknown_table_fails_closed_and_does_not_erase():
    from app.services.account_fulfillment import AccountProcessor
    table = Table('unclassified_private_data', MetaData(), Column('id', Integer, primary_key=True))
    table.create(engine)
    try:
        with SessionLocal() as db:
            first, _ = owners(db)
            rid = request_account_action(db, user_id=first, kind='delete').id
        AccountProcessor(db_factory=SessionLocal, enabled=True).once()
        with SessionLocal() as db:
            assert db.get(AccountRequest, rid).status == 'failed'
            assert db.get(AccountRequest, rid).reason == 'schema_policy_missing'
            assert not db.get(User, first).is_disabled
            assert db.query(Portfolio).filter_by(user_id=first).count() == 1
    finally:
        table.drop(engine)


@pytest.mark.parametrize('kind', ['export', 'delete'])
def test_effect_rollback_then_explicit_idempotent_retry(kind):
    from app.services.account_fulfillment import AccountProcessor
    from app.services.account_service import retry_account_action
    from app.models.account_lifecycle import AccountExport
    with SessionLocal() as db:
        first, _ = owners(db)
        rid = request_account_action(db, user_id=first, kind=kind).id
    def interrupted(*_):
        raise RuntimeError('private diagnostic must not leak')
    AccountProcessor(db_factory=SessionLocal, enabled=True, before_commit=interrupted).once()
    with SessionLocal() as db:
        assert db.get(AccountRequest, rid).status == 'failed'
        assert db.get(AccountRequest, rid).reason == 'effect_failed'
        assert not db.get(User, first).is_disabled
        assert db.query(Portfolio).filter_by(user_id=first).count() == 1
        assert db.query(AccountExport).count() == 0
        retry_account_action(db, user_id=first, request_id=rid, command_key='retry-1')
    AccountProcessor(db_factory=SessionLocal, enabled=True).once()
    with SessionLocal() as db:
        assert db.get(AccountRequest, rid).status == 'complete'
        if kind == 'export':
            assert retry_account_action(db, user_id=first, request_id=rid, command_key='retry-1').status == 'complete'
        assert db.query(AccountExport).count() == (1 if kind == 'export' else 0)


def test_command_reuse_conflicts_and_replay_survives_completion():
    from app.services.account_fulfillment import AccountProcessor
    from fastapi import HTTPException
    with SessionLocal() as db:
        first, _ = owners(db)
        rid = request_account_action(db, user_id=first, kind='export', command_key='same').id
        with pytest.raises(HTTPException) as error:
            request_account_action(db, user_id=first, kind='delete', command_key='same')
        assert error.value.status_code == 409
    AccountProcessor(db_factory=SessionLocal, enabled=True).once()
    with SessionLocal() as db:
        assert request_account_action(db, user_id=first, kind='export', command_key='same').id == rid
        assert request_account_action(db, user_id=first, kind='export', command_key='new').id != rid


def test_disabled_default_does_not_consume_pending_requests():
    from app.services.account_fulfillment import AccountProcessor
    with SessionLocal() as db:
        first, _ = owners(db)
        rid = request_account_action(db, user_id=first, kind='delete').id
    assert not AccountProcessor(db_factory=SessionLocal, enabled=False).once()
    with SessionLocal() as db:
        assert db.get(AccountRequest, rid).status == 'pending'
        assert not db.get(User, first).is_disabled


@pytest.mark.parametrize('limit', ['rows', 'bytes'])
def test_export_limits_fail_without_artifact(monkeypatch, limit):
    from app.services.account_fulfillment import AccountProcessor
    from app.models.account_lifecycle import AccountExport
    from app.core.config import settings
    monkeypatch.setattr(settings, 'ACCOUNT_EXPORT_MAX_ROWS' if limit == 'rows' else 'ACCOUNT_EXPORT_MAX_BYTES', 1)
    with SessionLocal() as db:
        first, _ = owners(db)
        rid = request_account_action(db, user_id=first, kind='export').id
    AccountProcessor(db_factory=SessionLocal, enabled=True).once()
    with SessionLocal() as db:
        assert db.get(AccountRequest, rid).reason == 'export_too_large'
        assert db.query(AccountExport).count() == 0


def test_expired_lease_recovers_and_stale_publisher_cannot_complete():
    from app.services.account_fulfillment import AccountProcessor
    processor = AccountProcessor(db_factory=SessionLocal, enabled=True)
    with SessionLocal() as db:
        first, _ = owners(db)
        rid = request_account_action(db, user_id=first, kind='export').id
    with SessionLocal.begin() as db:
        stale = processor.claim(db)
    with SessionLocal.begin() as db:
        db.get(AccountRequest, rid).lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    with SessionLocal.begin() as db:
        replacement = processor.claim(db)
    with SessionLocal.begin() as db:
        assert not processor.process(db, stale)
    with SessionLocal.begin() as db:
        assert processor.process(db, replacement)
    with SessionLocal() as db:
        assert db.get(AccountRequest, rid).attempts == 2
        assert db.get(AccountRequest, rid).status == 'complete'


def test_attempt_exhaustion_is_terminal(monkeypatch):
    from app.services.account_fulfillment import AccountProcessor
    from app.core.config import settings
    processor = AccountProcessor(db_factory=SessionLocal, enabled=True)
    with SessionLocal() as db:
        first, _ = owners(db)
        rid = request_account_action(db, user_id=first, kind='export').id
        row = db.get(AccountRequest, rid)
        row.status = 'processing'
        row.attempts = settings.ACCOUNT_MAX_ATTEMPTS
        row.lease_token = 'stale'
        row.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    assert processor.once()
    with SessionLocal() as db:
        row = db.get(AccountRequest, rid)
        assert (row.status, row.reason) == ('failed', 'attempts_exhausted')
        assert row.lease_token is None


@pytest.mark.parametrize('kind', ['delete', 'export'])
def test_corrupt_denormalized_owner_fails_closed(kind):
    from app.services.account_fulfillment import AccountProcessor
    from app.models.broker_connection import BrokerConnection
    with SessionLocal() as db:
        first, second = owners(db)
        p = db.query(Portfolio).filter_by(user_id=second).one()
        db.add(BrokerConnection(user_id=first, portfolio_id=p.id, broker_name='synthetic'))
        db.commit()
        rid = request_account_action(db, user_id=first, kind=kind).id
    AccountProcessor(db_factory=SessionLocal, enabled=True).once()
    with SessionLocal() as db:
        assert db.get(AccountRequest, rid).reason == 'ownership_mismatch'
        assert not db.get(User, first).is_disabled
        assert db.query(Portfolio).count() == 2


def test_owner_writer_rejects_erased_user():
    from app.services.import_lock import lock_import_owner
    from app.core.errors import PublicServiceError
    with SessionLocal() as db:
        first, _ = owners(db)
        db.get(User, first).is_disabled = True
        db.commit()
        with pytest.raises(PublicServiceError):
            lock_import_owner(db, user_id=first)


def test_authenticated_download_and_retry_boundary(client, monkeypatch):
    from app.core.config import settings
    from app.services.account_fulfillment import AccountProcessor
    monkeypatch.setenv('PINSIGHT_SYNTHETIC_ONLY', 'true')
    monkeypatch.setattr(settings, 'AUTH_ENABLED', True)
    monkeypatch.setattr(settings, 'LOCAL_IDENTITY_ENABLED', True)
    first = {'Authorization': 'Bearer local-fixture-1', 'Idempotency-Key': 'api-export'}
    second = {'Authorization': 'Bearer local-fixture-2'}
    assert client.get('/api/v1/account/requests').status_code == 401
    response = client.post('/api/v1/account/requests/export', headers=first)
    assert response.status_code == 202
    rid = response.json()['id']
    AccountProcessor(db_factory=SessionLocal, enabled=True).once()
    path = f'/api/v1/account/requests/{rid}/download'
    assert client.get(path, headers=second).status_code == 404
    response = client.get(path, headers=first)
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'private, no-store'
    assert response.headers['content-type'] == 'application/zip'
    assert zipfile.is_zipfile(io.BytesIO(response.content))
    assert client.post(f'/api/v1/account/requests/{rid}/retry', headers=second).status_code == 422
    assert client.post(f'/api/v1/account/requests/{rid}/retry', headers={**second, 'Idempotency-Key': 'x'}).status_code == 404


def test_synthetic_reseed_does_not_restore_erased_fixture(monkeypatch):
    from app.local_runtime import seed
    from app.services.account_fulfillment import AccountProcessor
    with SessionLocal.begin() as db:
        seed(db)
    with SessionLocal() as db:
        first = db.query(User).order_by(User.id).first().id
        request_account_action(db, user_id=first, kind='delete')
    AccountProcessor(db_factory=SessionLocal, enabled=True).once()
    with SessionLocal.begin() as db:
        seed(db)
    with SessionLocal() as db:
        assert db.get(User, first).is_disabled
        assert db.query(Portfolio).filter_by(user_id=first).count() == 0


@pytest.mark.parametrize('overrides', [
    {'APP_ENV': 'production'}, {'AUTH_ENABLED': False}, {'LOCAL_IDENTITY_ENABLED': False},
])
def test_fulfillment_cannot_enable_outside_guarded_profile(monkeypatch, overrides):
    from app.core.config import Settings
    monkeypatch.setenv('PINSIGHT_SYNTHETIC_ONLY', 'true')
    values = dict(APP_ENV='test', AUTH_ENABLED=True, LOCAL_IDENTITY_ENABLED=True,
                  ACCOUNT_FULFILLMENT_ENABLED=True, SUPABASE_URL='http://identity.invalid')
    values.update(overrides)
    with pytest.raises(ValueError):
        Settings(_env_file=None, **values)


def test_fulfillment_requires_synthetic_opt_in(monkeypatch):
    from app.core.config import Settings
    monkeypatch.delenv('PINSIGHT_SYNTHETIC_ONLY', raising=False)
    with pytest.raises(ValueError):
        Settings(_env_file=None, APP_ENV='test', AUTH_ENABLED=True, LOCAL_IDENTITY_ENABLED=True,
                 ACCOUNT_FULFILLMENT_ENABLED=True, SUPABASE_URL='http://identity.invalid')


def test_w9_runtime_has_independent_volume_and_no_host_database_port():
    from pathlib import Path
    import yaml
    root = Path(__file__).resolve().parents[2]
    runtime = yaml.safe_load((root / 'compose.w9.yml').read_text())
    assert runtime['services']['gateway']['ports'] == ['127.0.0.1:58009:8000', '127.0.0.1:3009:3000']
    for service in ('postgres', 'api', 'worker', 'frontend'):
        assert 'ports' not in runtime['services'][service]
        assert runtime['services'][service]['networks'] == ['private']
    assert runtime['networks']['private']['internal'] is True
    for service in ('api', 'worker', 'migrate', 'seed'):
        env = runtime['services'][service]['environment']
        assert env['ACCOUNT_FULFILLMENT_ENABLED'] == 'true'
        assert env['PINSIGHT_SYNTHETIC_ONLY'] == 'true'
    script = (root / 'scripts/local_release.py').read_text()
    assert "'pinsight-w9-local'" in script and "'compose.w9.yml'" in script


def test_migration_recovers_legacy_unleased_processing_requests(tmp_path, monkeypatch):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from app.core.config import settings
    url = f'sqlite:///{tmp_path / "account-upgrade.db"}'
    monkeypatch.setattr(settings, 'DATABASE_URL', url)
    config = Config(str(Path(__file__).parents[1] / 'alembic.ini'))
    command.upgrade(config, 'e14b508c729a')
    legacy = create_engine(url)
    try:
        with legacy.begin() as db:
            db.execute(text("INSERT INTO users (id, supabase_user_id) VALUES (1, 'synthetic-legacy')"))
            db.execute(text("INSERT INTO account_requests (user_id,kind,status,created_at) VALUES (1,'export','processing',CURRENT_TIMESTAMP), (1,'delete','failed',CURRENT_TIMESTAMP)"))
        command.upgrade(config, 'head')
        with legacy.connect() as db:
            rows = db.execute(text('SELECT status,attempts,lease_token,finished_at FROM account_requests ORDER BY id')).all()
            assert rows[0] == ('pending', 0, None, None)
            assert rows[1].status == 'failed' and rows[1].finished_at is not None
    finally:
        legacy.dispose()
