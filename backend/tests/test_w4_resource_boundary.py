"""Ingress and parser budgets protect all upload paths before expensive work."""
import asyncio
import multiprocessing

import pytest


def run_boundary(messages, *, headers=(), path='/api/v1/upload/parse', timeout=None):
    from app.core.upload_boundary import UploadBoundaryMiddleware
    output = []
    reached = []
    async def app(scope, receive, send):
        reached.append(await receive())
        await send({'type': 'http.response.start', 'status': 204, 'headers': []})
        await send({'type': 'http.response.body', 'body': b''})
    async def receive():
        if timeout:
            await asyncio.sleep(timeout)
        return messages.pop(0)
    async def send(event):
        output.append(event)
    asyncio.run(UploadBoundaryMiddleware(app)(
        {'type': 'http', 'method': 'POST', 'path': path, 'headers': list(headers)}, receive, send,
    ))
    return output, reached


@pytest.mark.parametrize('path', [
    '/api/v1/upload/parse', '/api/v1/upload/confirm', '/api/v1/upload/v2/confirm',
    '/api/v1/portfolio/upload', '/api/v1/portfolios/1/refresh',
])
def test_chunked_body_limit_is_checked_before_multipart_parser(monkeypatch, path):
    from app.core.config import settings
    monkeypatch.setattr(settings, 'UPLOAD_MAX_FILE_BYTES', 3)
    monkeypatch.setattr(settings, 'UPLOAD_MAX_MULTIPART_OVERHEAD_BYTES', 2, raising=False)
    events, reached = run_boundary([
        {'type': 'http.request', 'body': b'123', 'more_body': True},
        {'type': 'http.request', 'body': b'456', 'more_body': False},
    ], path=path)
    assert events[0]['status'] == 413 and not reached


def test_exact_body_limit_replays_the_identical_bytes(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, 'UPLOAD_MAX_FILE_BYTES', 3)
    monkeypatch.setattr(settings, 'UPLOAD_MAX_MULTIPART_OVERHEAD_BYTES', 2, raising=False)
    events, reached = run_boundary([{'type': 'http.request', 'body': b'12345', 'more_body': False}])
    assert events[0]['status'] == 204
    assert reached[0]['body'] == b'12345'


def test_declared_oversize_rejects_without_receiving_a_body(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, 'UPLOAD_MAX_FILE_BYTES', 3)
    monkeypatch.setattr(settings, 'UPLOAD_MAX_MULTIPART_OVERHEAD_BYTES', 2, raising=False)
    events, reached = run_boundary([], headers=[(b'content-length', b'6')])
    assert events[0]['status'] == 413 and not reached


def test_body_receive_deadline_returns_bounded_timeout(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, 'UPLOAD_BODY_TIMEOUT_SECONDS', .001, raising=False)
    events, reached = run_boundary([], timeout=.1)
    assert events[0]['status'] == 408 and not reached


@pytest.mark.parametrize('header', [b'-1', b'private-' * 100, b'1.5'])
def test_invalid_lengths_are_not_echoed(header):
    events, reached = run_boundary([], headers=[(b'content-length', header)])
    assert events[0]['status'] == 400 and not reached
    assert b'private-' not in events[1]['body']


def test_upload_validation_response_does_not_echo_raw_form_values(client):
    raw = 'private-' * 10000
    response = client.post('/api/v1/portfolios/1/refresh',
        files={'file': ('synthetic.csv', b'ticker,quantity,average_cost\nSYNTH,1,100\n')},
        data={'column_mapping': '{}', 'expected_revision_id': raw})
    assert response.status_code == 422
    assert len(response.content) < 4096 and 'private-' not in response.text


def test_real_parser_worker_preserves_csv_values(monkeypatch):
    from app.core.config import settings
    from app.services.upload_parser import load_dataframe_isolated
    monkeypatch.setattr(settings, 'UPLOAD_ISOLATE_PARSER', True)
    result = asyncio.run(load_dataframe_isolated('synthetic.csv', b'ticker,quantity,average_cost\nSYNTH,3,100\n'))
    assert result.iloc[0].to_dict() == {'ticker': 'SYNTH', 'quantity': '3', 'average_cost': '100'}


def test_parser_timeout_terminates_worker_and_leaves_no_children(monkeypatch):
    from app.core.config import settings
    from app.services.upload_parser import load_dataframe_isolated
    from app.services.upload_file_utils import UploadServiceError
    monkeypatch.setattr(settings, 'UPLOAD_ISOLATE_PARSER', True)
    monkeypatch.setattr(settings, 'UPLOAD_PARSE_TIMEOUT_SECONDS', .001)
    before = {child.pid for child in multiprocessing.active_children()}
    with pytest.raises(UploadServiceError) as error:
        asyncio.run(load_dataframe_isolated('synthetic.csv', b'ticker,quantity,average_cost\nSYNTH,3,100\n'))
    assert error.value.status_code == 413
    assert {child.pid for child in multiprocessing.active_children()} == before


def test_busy_ingress_has_a_bounded_queue_without_reading_another_body(monkeypatch):
    from app.core.config import settings
    from app.core.upload_boundary import UploadBoundaryMiddleware
    monkeypatch.setattr(settings, 'UPLOAD_MAX_CONCURRENT_REQUESTS', 1)
    monkeypatch.setattr(settings, 'UPLOAD_QUEUE_TIMEOUT_SECONDS', .001)
    async def exercise():
        entered, finish = asyncio.Event(), asyncio.Event()
        output = [[], []]
        reads = [0, 0]
        async def app(scope, receive, send):
            await receive()
            entered.set()
            await finish.wait()
            await send({'type': 'http.response.start', 'status': 204, 'headers': []})
            await send({'type': 'http.response.body', 'body': b''})
        middleware = UploadBoundaryMiddleware(app)
        async def request(number):
            async def receive():
                reads[number] += 1
                return {'type': 'http.request', 'body': b'x', 'more_body': False}
            async def send(event):
                output[number].append(event)
            await middleware({'type': 'http', 'method': 'POST', 'path': '/api/v1/upload/parse', 'headers': []}, receive, send)
        first = asyncio.create_task(request(0))
        await entered.wait()
        await request(1)
        assert output[1][0]['status'] == 429 and reads[1] == 0
        finish.set()
        await first
        assert output[0][0]['status'] == 204
    asyncio.run(exercise())


@pytest.mark.parametrize('field', ['UPLOAD_BODY_TIMEOUT_SECONDS', 'UPLOAD_QUEUE_TIMEOUT_SECONDS', 'UPLOAD_PARSE_TIMEOUT_SECONDS',
                                   'UPLOAD_DB_LOCK_TIMEOUT_SECONDS', 'UPLOAD_DB_STATEMENT_TIMEOUT_SECONDS'])
@pytest.mark.parametrize('value', [float('inf'), float('nan'), 0, -1])
def test_resource_configuration_cannot_disable_deadlines_with_nonfinite_values(field, value):
    from app.core.config import Settings
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
def test_explicit_cell_text_budget_is_shared_by_both_formats(extension, monkeypatch):
    from app.core.config import settings
    from app.services.upload_file_utils import load_dataframe_from_upload, UploadServiceError
    from tests.test_w4_financial_identifier_contract import source_file
    monkeypatch.setattr(settings, 'UPLOAD_MAX_CELL_CHARACTERS', 20)
    assert len(load_dataframe_from_upload(f'synthetic.{extension}', source_file(extension, notes='x' * 20))) == 1
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload(f'synthetic.{extension}', source_file(extension, notes='x' * 21))
    assert error.value.status_code == 413
