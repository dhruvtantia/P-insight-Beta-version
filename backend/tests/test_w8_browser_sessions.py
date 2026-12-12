"""Synthetic browser sessions retain W2 access-token rejection and owner scope."""

import time

import pytest

from app.core.config import settings


@pytest.fixture
def local_browser(monkeypatch):
    monkeypatch.setattr(settings, 'APP_ENV', 'test')
    monkeypatch.setattr(settings, 'AUTH_ENABLED', True)
    monkeypatch.setattr(settings, 'LOCAL_IDENTITY_ENABLED', True)
    monkeypatch.setenv('PINSIGHT_SYNTHETIC_ONLY', 'true')


def login(client, account='first'):
    response = client.post('/local/session', json={'account': account})
    assert response.status_code == 200
    return response.json()


def headers(session):
    return {'Authorization': 'Bearer ' + session['access_token']}


def test_unique_local_login_logout_and_new_login(client, local_browser):
    first, other_session = login(client), login(client)
    second_owner = login(client, 'second')
    assert first['access_token'] != other_session['access_token']
    assert first['user_id'] == other_session['user_id'] != second_owner['user_id']
    assert int(time.time()) < first['expires_at'] <= int(time.time()) + 3600
    assert client.get('/api/v1/portfolios/', headers=headers(first)).status_code == 200
    assert client.post('/api/v1/account/logout', headers=headers(first)).status_code == 204
    assert client.get('/api/v1/portfolios/', headers=headers(first)).status_code == 401
    for session in (other_session, second_owner, login(client)):
        assert client.get('/api/v1/portfolios/', headers=headers(session)).status_code == 200


@pytest.mark.parametrize('guard', ['production', 'staging', 'identity', 'authentication', 'synthetic'])
def test_local_session_not_available_without_every_guard(client, local_browser, monkeypatch, guard):
    if guard in ('production', 'staging'):
        monkeypatch.setattr(settings, 'APP_ENV', guard)
    elif guard == 'identity':
        monkeypatch.setattr(settings, 'LOCAL_IDENTITY_ENABLED', False)
    elif guard == 'authentication':
        monkeypatch.setattr(settings, 'AUTH_ENABLED', False)
    else:
        monkeypatch.delenv('PINSIGHT_SYNTHETIC_ONLY')
    assert client.post('/local/session', json={'account': 'first'}).status_code == 404


@pytest.mark.parametrize('body', [{'account': 'third'}, {'account': 1}, {}, {'account': 'first', 'token': 'unexpected'}])
def test_local_session_input_is_closed(client, local_browser, body):
    assert client.post('/local/session', json=body).status_code == 422


def test_expired_and_malformed_browser_sessions_reject(client, local_browser):
    session = login(client)
    token = session['access_token']
    prefix, expiry, nonce = token.split('.')
    for bad in [f'{prefix}.{int(time.time())-1}.{nonce}', f'{prefix}.{int(time.time())+7200}.{nonce}',
                f'{prefix}.invalid.{nonce}', f'{prefix}.{expiry}.short', token + '.extra']:
        assert client.get('/api/v1/portfolios/', headers={'Authorization': 'Bearer ' + bad}).status_code == 401


def test_browser_sessions_keep_two_owner_boundaries(client, local_browser):
    first, second = login(client), login(client, 'second')
    created = client.post('/api/v1/portfolios/', headers=headers(first), json={'name': 'Owner one', 'source': 'manual'})
    assert created.status_code == 200
    pid = created.json()['id']
    assert client.get(f'/api/v1/portfolios/{pid}', headers=headers(second)).status_code == 404
    assert client.delete(f'/api/v1/portfolios/{pid}', headers=headers(second)).status_code == 404
    assert client.get('/api/v1/portfolios/', headers=headers(second)).json()['portfolios'] == []


def test_restore_epoch_invalidates_old_browser_sessions_only(client, local_browser, monkeypatch):
    legacy = login(client)
    monkeypatch.setattr(settings, 'LOCAL_BROWSER_SESSION_EPOCH', 'a' * 32)
    first = login(client)
    assert len(first['access_token'].split('.')) == 4
    assert client.get('/api/v1/portfolios/', headers=headers(legacy)).status_code == 401
    assert client.get('/api/v1/portfolios/', headers=headers(first)).status_code == 200
    monkeypatch.setattr(settings, 'LOCAL_BROWSER_SESSION_EPOCH', 'b' * 32)
    assert client.get('/api/v1/portfolios/', headers=headers(first)).status_code == 401
    assert client.get('/api/v1/portfolios/', headers=headers(login(client))).status_code == 200
    assert client.get('/api/v1/portfolios/', headers={'Authorization': 'Bearer local-fixture-1'}).status_code == 200
