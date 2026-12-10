"""Every HTTP import wrapper shares atomic, retry-stable acceptance."""
from hashlib import sha256

import pytest

from tests.test_upload_command_ownership import (
    upload_accounts, _database_state, COMMAND_URLS, MAPPING,
)

__all__ = ['upload_accounts']  # pytest fixture shared by these acceptance tests.

CSV = b'ticker,name,quantity,average_cost,current_price,sector\nSYNTH,Synthetic,3,100,110,Technology\n'


def post(client, url, accounts, key='synthetic-repeat', content=CSV, account='first'):
    return client.post(url, headers=accounts.headers(account), files={'file': ('synthetic.csv', content)}, data={
        'column_mapping': MAPPING, 'source_digest': sha256(content).hexdigest(), 'import_command_id': key,
    })


@pytest.mark.parametrize('url', COMMAND_URLS + ['refresh'])
def test_all_wrappers_replay_original_response_without_any_saved_data_change(client, upload_accounts, url):
    if url == 'refresh':
        created = post(client, '/api/v1/upload/v2/confirm', upload_accounts, key='synthetic-create')
        assert created.status_code == 200
        url = f'/api/v1/portfolios/{created.json()["portfolio_id"]}/refresh'
    first = post(client, url, upload_accounts)
    assert first.status_code == 200, first.text
    before = _database_state()
    again = post(client, url, upload_accounts)
    assert again.status_code == 200, again.text
    assert again.json() == first.json()
    assert _database_state() == before
    changed = post(client, url, upload_accounts, content=CSV.replace(b',3,100', b',4,100'))
    assert changed.status_code == 409
    assert _database_state() == before


@pytest.mark.parametrize('url', COMMAND_URLS + ['refresh'])
@pytest.mark.parametrize('missing', ['source_digest', 'import_command_id'])
def test_all_authenticated_wrappers_require_retry_evidence(client, upload_accounts, url, missing):
    if url == 'refresh':
        created = post(client, '/api/v1/upload/v2/confirm', upload_accounts, key='synthetic-create')
        assert created.status_code == 200
        url = f'/api/v1/portfolios/{created.json()["portfolio_id"]}/refresh'
    fields = {'column_mapping': MAPPING, 'source_digest': sha256(CSV).hexdigest(), 'import_command_id': 'synthetic-required'}
    del fields[missing]
    before = _database_state()
    response = client.post(url, headers=upload_accounts.headers(), files={'file': ('synthetic.csv', CSV)}, data=fields)
    assert response.status_code == 422
    assert _database_state() == before


def test_same_create_command_can_replay_across_compatibility_wrappers(client, upload_accounts):
    responses = [post(client, url, upload_accounts) for url in COMMAND_URLS]
    assert all(response.status_code == 200 for response in responses)
    from app.db.database import SessionLocal
    from app.models.revision import PortfolioRevision
    with SessionLocal() as db:
        assert db.query(PortfolioRevision).count() == 1


@pytest.mark.parametrize('failure', ['revision', 'snapshot', 'receipt', 'commit'])
def test_acceptance_failure_rolls_back_source_revision_snapshot_and_receipt(client, upload_accounts, monkeypatch, failure):
    from app.services import import_command_service
    from app.services.snapshot_service import SnapshotService
    from app.services.revision_service import RevisionService
    from sqlalchemy.orm import Session

    baseline = post(client, '/api/v1/upload/v2/confirm', upload_accounts, key='baseline')
    assert baseline.status_code == 200
    before = _database_state()
    def fail(*args, **kwargs):
        raise RuntimeError('synthetic injected acceptance failure')
    if failure == 'revision':
        original = RevisionService.accept
        def stage_then_fail(self, **kwargs):
            original(self, **kwargs)
            fail()
        monkeypatch.setattr(RevisionService, 'accept', stage_then_fail)
    elif failure == 'snapshot':
        monkeypatch.setattr(SnapshotService, 'capture', fail)
    elif failure == 'receipt':
        monkeypatch.setattr(import_command_service, 'save_receipt', fail)
    else:
        monkeypatch.setattr(Session, 'commit', fail)
    response = post(client, '/api/v1/upload/v2/confirm', upload_accounts, key='must-rollback')
    assert response.status_code == 500
    assert _database_state() == before


def test_local_compatibility_without_evidence_has_a_deterministic_safe_retry(client, monkeypatch):
    import app.api.v1.endpoints.upload as endpoint
    async def noop(*args, **kwargs):
        pass
    monkeypatch.setattr(endpoint, 'run_background_enrichment', noop)
    fields = {'column_mapping': MAPPING}
    first = client.post('/api/v1/upload/v2/confirm', files={'file': ('synthetic.csv', CSV)}, data=fields)
    assert first.status_code == 200
    before = _database_state()
    second = client.post('/api/v1/upload/v2/confirm', files={'file': ('synthetic.csv', CSV)}, data=fields)
    assert second.status_code == 200
    assert second.json() == first.json()
    assert _database_state() == before


def test_deleting_an_import_retains_a_retry_conflict_tombstone(client, upload_accounts):
    result = post(client, '/api/v1/upload/v2/confirm', upload_accounts)
    assert result.status_code == 200
    portfolio = result.json()['portfolio_id']
    assert client.delete(f'/api/v1/portfolios/{portfolio}', headers=upload_accounts.headers()).status_code == 200
    before = _database_state()
    assert post(client, '/api/v1/upload/v2/confirm', upload_accounts).status_code == 409
    assert _database_state() == before


def test_lost_commit_acknowledgement_replays_the_durable_receipt(client, upload_accounts, monkeypatch):
    from app.services import import_command_service
    from app.core.config import settings
    from app.db.database import SessionLocal
    from app.models.import_command import ImportCommand
    monkeypatch.setattr(settings, 'UPLOAD_SCHEDULE_ENRICHMENT', False)
    original = import_command_service.commit_acceptance
    def commit_then_disconnect(db):
        original(db)
        raise RuntimeError('synthetic lost commit acknowledgement')
    monkeypatch.setattr(import_command_service, 'commit_acceptance', commit_then_disconnect)
    first = post(client, '/api/v1/upload/v2/confirm', upload_accounts)
    assert first.status_code == 500
    after_commit = _database_state()
    monkeypatch.setattr(import_command_service, 'commit_acceptance', original)
    replay = post(client, '/api/v1/upload/v2/confirm', upload_accounts)
    assert replay.status_code == 200
    assert _database_state() == after_commit
    with SessionLocal() as db:
        assert replay.json() == db.query(ImportCommand).one().result['response']


def test_unowned_local_refresh_detects_a_superseded_receipt(client):
    files = {'file': ('synthetic.csv', CSV)}
    created = client.post('/api/v1/upload/v2/confirm', files=files,
        data={'column_mapping': MAPPING, 'import_command_id': 'local-create'})
    assert created.status_code == 200
    path = f'/api/v1/portfolios/{created.json()["portfolio_id"]}/refresh'
    for key in ('local-first', 'local-second'):
        assert client.post(path, files=files, data={'column_mapping': MAPPING, 'import_command_id': key}).status_code == 200
    before = _database_state()
    assert client.post(path, files=files, data={'column_mapping': MAPPING, 'import_command_id': 'local-first'}).status_code == 409
    assert _database_state() == before
