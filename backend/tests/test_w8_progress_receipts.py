"""Refresh acknowledgements identify the accepted work without another mutable read."""
from hashlib import sha256
import json

from app.core.config import settings


def test_refresh_ack_returns_exact_revision_and_job(client, monkeypatch):
    monkeypatch.setattr(settings, 'AUTH_ENABLED', True)
    monkeypatch.setattr(settings, 'LOCAL_IDENTITY_ENABLED', True)
    monkeypatch.setattr(settings, 'UPLOAD_SCHEDULE_ENRICHMENT', True)
    monkeypatch.setenv('PINSIGHT_SYNTHETIC_ONLY', 'true')
    headers = {'Authorization': 'Bearer local-fixture-1'}
    content = b'ticker,quantity,average_cost\nW8RECEIPT,2,10\n'
    mapping = json.dumps({'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost'})
    data = {'source_digest': sha256(content).hexdigest(), 'import_command_id': 'w8-create', 'column_mapping': mapping}
    created = client.post('/api/v1/upload/v2/confirm', headers=headers,
                          files={'file': ('receipt.csv', content)}, data=data)
    assert created.status_code == 200
    original = created.json()
    refresh = {**data, 'import_command_id': 'w8-refresh', 'expected_revision_id': str(original['revision_id'])}
    path = f"/api/v1/portfolios/{original['portfolio_id']}/refresh"
    result = client.post(path, headers=headers, files={'file': ('receipt.csv', content)}, data=refresh)
    assert result.status_code == 200
    saved = result.json()
    assert saved['revision_id'] != original['revision_id']
    assert saved['job_id'] != original['job_id']
    job = client.get(f"/api/v1/upload/jobs/{saved['job_id']}", headers=headers).json()
    assert job['revision_id'] == saved['revision_id'] and job['portfolio_id'] == original['portfolio_id']
    replay = client.post(path, headers=headers, files={'file': ('receipt.csv', content)}, data=refresh)
    assert replay.status_code == 200 and replay.json() == saved
    # A later accepted refresh must not make this old command select newer work.
    newer = client.post(path, headers=headers, files={'file': ('receipt.csv', content)},
                        data={**data, 'import_command_id': 'w8-newer', 'expected_revision_id': str(saved['revision_id'])})
    assert newer.status_code == 200
    assert newer.json()['revision_id'] != saved['revision_id']
    replay = client.post(path, headers=headers, files={'file': ('receipt.csv', content)}, data=refresh)
    assert replay.status_code == 409
