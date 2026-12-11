"""Original bytes belong to the owner and commit atomically with acceptance."""
from hashlib import sha256

import pytest
from sqlalchemy import select

from app.db.database import SessionLocal
from app.models.revision import SourceObject
from app.services.revision_service import RevisionService
from tests.test_revision_service import setup_portfolios, holding


def test_original_bytes_survive_new_session_and_are_owner_scoped():
    owner, other, portfolio, _ = setup_portfolios()
    content = b'\xef\xbb\xbfticker,quantity,average_cost\r\nTCS,1,100\r\n'
    with SessionLocal.begin() as db:
        revision = RevisionService(db, user_id=owner).accept_upload(
            portfolio_id=portfolio, filename='../../original.csv', content=content,
            holdings=[holding('TCS')], idempotency_key='original',
        )
        revision_id = revision.id
        source = db.get(SourceObject, revision.source_object_id)
        assert source.storage_key is not None
        assert source.sha256_digest == sha256(content).hexdigest()
    with SessionLocal() as db:
        assert RevisionService(db, user_id=owner).source_content(
            portfolio_id=portfolio, revision_id=revision_id,
        ) == content
        assert RevisionService(db, user_id=other).source_content(
            portfolio_id=portfolio, revision_id=revision_id,
        ) is None


def test_failed_acceptance_leaves_no_stored_bytes():
    from app.models.source_blob import SourceBlob
    owner, _, portfolio, _ = setup_portfolios()
    with pytest.raises(RuntimeError, match='after storage'):
        with SessionLocal.begin() as db:
            RevisionService(db, user_id=owner).accept_upload(
                portfolio_id=portfolio, filename='original.csv', content=b'original',
                holdings=[holding('TCS')],
            )
            assert db.scalars(select(SourceBlob)).one().content == b'original'
            raise RuntimeError('after storage')
    with SessionLocal() as db:
        assert db.scalars(select(SourceBlob)).all() == []
        assert db.scalars(select(SourceObject)).all() == []


def test_source_reuse_and_last_reference_deletion_are_transactional():
    from app.models.source_blob import SourceBlob
    from app.models.portfolio import Portfolio
    from app.services.source_storage import DatabaseSourceStorage
    owner, other, first, second = setup_portfolios()
    with SessionLocal.begin() as db:
        third = Portfolio(user_id=owner, name='Same owner', source='uploaded')
        db.add(third)
        db.flush()
        third_id = third.id
        for user, portfolio in [(owner, first), (owner, third_id), (other, second)]:
            service = RevisionService(db, user_id=user)
            service.accept_upload(portfolio_id=portfolio, filename='x.csv', content=b'same',
                                  holdings=[holding('TCS')], idempotency_key=str(portfolio))
        assert len(db.scalars(select(SourceBlob)).all()) == 2
        key = db.scalar(select(SourceObject).where(SourceObject.user_id == owner)).storage_key
    with SessionLocal.begin() as db:
        # An opaque key is not a bearer credential, even for direct adapter calls.
        storage = DatabaseSourceStorage(db, user_id=other)
        assert storage.read(key) is None
        storage.delete(key)
        RevisionService(db, user_id=owner).remove_for_portfolio(portfolio_id=first)
        assert DatabaseSourceStorage(db, user_id=owner).read(key) == b'same'
    with pytest.raises(RuntimeError):
        with SessionLocal.begin() as db:
            RevisionService(db, user_id=owner).remove_for_portfolio(portfolio_id=third_id)
            assert DatabaseSourceStorage(db, user_id=owner).read(key) is None
            raise RuntimeError('rollback delete')
    with SessionLocal.begin() as db:
        assert DatabaseSourceStorage(db, user_id=owner).read(key) == b'same'
        RevisionService(db, user_id=owner).remove_for_portfolio(portfolio_id=third_id)
    with SessionLocal() as db:
        assert DatabaseSourceStorage(db, user_id=owner).read(key) is None
        assert len(db.scalars(select(SourceBlob)).all()) == 1  # Other owner remains.


def test_storage_failure_preserves_previous_revision(monkeypatch):
    from app.services.source_storage import DatabaseSourceStorage
    owner, _, portfolio, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        old = RevisionService(db, user_id=owner).accept_upload(
            portfolio_id=portfolio, filename='old.csv', content=b'old', holdings=[holding('OLD')],
        ).id
    def fail(*args):
        raise OSError('synthetic storage failure')
    monkeypatch.setattr(DatabaseSourceStorage, 'put', fail)
    with pytest.raises(OSError):
        with SessionLocal.begin() as db:
            RevisionService(db, user_id=owner).accept_upload(
                portfolio_id=portfolio, filename='new.csv', content=b'new', holdings=[holding('NEW')],
            )
    with SessionLocal() as db:
        service = RevisionService(db, user_id=owner)
        assert service.get_active(portfolio_id=portfolio).id == old
        assert service.source_content(portfolio_id=portfolio, revision_id=old) == b'old'
        assert len(db.scalars(select(SourceObject)).all()) == 1


@pytest.mark.parametrize('corruption', ['missing', 'changed'])
def test_missing_or_corrupt_source_fails_closed(corruption):
    from app.models.source_blob import SourceBlob
    from app.services.revision_service import RevisionConflict
    owner, _, portfolio, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        revision_id = RevisionService(db, user_id=owner).accept_upload(
            portfolio_id=portfolio, filename='x.csv', content=b'original', holdings=[holding('TCS')],
        ).id
        blob = db.scalars(select(SourceBlob)).one()
        if corruption == 'missing':
            db.delete(blob)
        else:
            blob.content = b'tampered'
    with SessionLocal() as db:
        with pytest.raises(RevisionConflict, match='integrity'):
            RevisionService(db, user_id=owner).source_content(
                portfolio_id=portfolio, revision_id=revision_id,
            )


def test_migration_preserves_metadata_without_inventing_source(tmp_path, monkeypatch):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect
    from app.core.config import settings
    url = f'sqlite:///{tmp_path / "storage.db"}'
    monkeypatch.setattr(settings, 'DATABASE_URL', url)
    config = Config(str(Path(__file__).parents[1] / 'alembic.ini'))
    command.upgrade(config, '9c6e8f4a2b11')
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO users (id, supabase_user_id) VALUES (1, 'synthetic')")
        conn.exec_driver_sql("INSERT INTO source_objects (user_id, sha256_digest, filename, media_type, byte_size, created_at) VALUES (1, 'old-digest', 'old.csv', 'text/csv', 3, CURRENT_TIMESTAMP)")
    command.upgrade(config, 'head')
    assert 'source_blobs' in inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert conn.exec_driver_sql('SELECT storage_key FROM source_objects').scalar() is None
        assert conn.exec_driver_sql('SELECT count(*) FROM source_blobs').scalar() == 0
    command.downgrade(config, '9c6e8f4a2b11')
    command.upgrade(config, 'head')
    engine.dispose()


def test_direct_storage_bounds_and_retry_deduplication(monkeypatch):
    from app.models.source_blob import SourceBlob
    from app.core.config import settings
    owner, _, portfolio, _ = setup_portfolios()
    monkeypatch.setattr(settings, 'UPLOAD_MAX_FILE_BYTES', 4)
    for content in [b'', b'12345']:
        with pytest.raises(ValueError, match='storage bounds'):
            with SessionLocal.begin() as db:
                RevisionService(db, user_id=owner).accept_upload(
                    portfolio_id=portfolio, filename='x.csv', content=content,
                    holdings=[holding('TCS')],
                )
    for _ in range(2):
        with SessionLocal.begin() as db:
            RevisionService(db, user_id=owner).accept_upload(
                portfolio_id=portfolio, filename='x.csv', content=b'1234',
                holdings=[holding('TCS')], idempotency_key='same-command',
            )
    with SessionLocal() as db:
        assert len(db.scalars(select(SourceBlob)).all()) == 1
        assert len(db.scalars(select(SourceObject)).all()) == 1
