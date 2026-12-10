"""Mapping commands must be unambiguous and errors bounded."""
import json

import pytest

from app.ingestion.column_detector import REQUIRED_FIELDS, OPTIONAL_FIELDS
from app.services.upload_file_utils import parse_column_mapping, validate_column_mapping, UploadServiceError

BASE = {'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost'}


@pytest.mark.parametrize('value', [
    '{"ticker":"ticker","quantity":"price","quantity":"quantity","average_cost":"average_cost"}',
    '{"ticker":"ticker","quantity":"quantity","quantity":"quantity","average_cost":"average_cost"}',
    '{"ticker":"ticker","quantity":"price","\\u0071uantity":"quantity","average_cost":"average_cost"}',
])
def test_duplicate_decoded_mapping_keys_are_rejected(value):
    with pytest.raises(UploadServiceError) as error:
        parse_column_mapping(value)
    assert error.value.status_code == 422
    assert 'duplicate' in error.value.detail.lower()


def test_mapping_json_exact_byte_boundary_and_overflow():
    value = json.dumps(BASE)
    exact = value + ' ' * (32 * 1024 - len(value))
    assert parse_column_mapping(exact) == BASE
    with pytest.raises(UploadServiceError) as error:
        parse_column_mapping(exact + ' ')
    assert error.value.status_code == 413


def test_mapping_json_byte_limit_is_not_a_character_limit():
    value = json.dumps({**BASE, 'name': '界' * 12000}, ensure_ascii=False)
    assert len(value) < 32 * 1024 < len(value.encode())
    with pytest.raises(UploadServiceError) as error:
        parse_column_mapping(value)
    assert error.value.status_code == 413


def test_maximum_valid_escaped_unicode_labels_fit_command_limit():
    fields = sorted(REQUIRED_FIELDS | OPTIONAL_FIELDS)
    mapping = {field: '😀' * 255 + str(index) for index, field in enumerate(fields)}
    assert all(len(label) == 256 for label in mapping.values())
    encoded = json.dumps(mapping)
    assert len(encoded.encode()) < 32 * 1024
    assert parse_column_mapping(encoded) == mapping
    validate_column_mapping(mapping, list(mapping.values()))


@pytest.mark.parametrize('value', ['[' * 4000 + ']' * 4000, '{"ticker":', 'null', '{"ticker":NaN}'])
def test_malformed_deep_or_wrong_type_mapping_returns_bounded_error(value):
    with pytest.raises(UploadServiceError) as error:
        parse_column_mapping(value)
    assert error.value.status_code == 422
    assert len(error.value.detail) <= 256


@pytest.mark.parametrize('kind', ['field', 'column'])
def test_mapping_errors_do_not_echo_untrusted_labels(kind):
    secret = 'private-label-' * 1500
    mapping = {**BASE, secret: 'ticker'} if kind == 'field' else {**BASE, 'quantity': secret}
    with pytest.raises(UploadServiceError) as error:
        validate_column_mapping(mapping, list(BASE.values()))
    assert error.value.status_code == 422
    assert len(error.value.detail) <= 256
    assert secret not in error.value.detail


@pytest.mark.parametrize('path', [
    '/api/v1/upload/parse', '/api/v1/upload/confirm', '/api/v1/upload/v2/confirm',
    '/api/v1/portfolios/999999/refresh',
])
@pytest.mark.parametrize('kind', ['duplicate', 'oversized', 'unknown_column'])
def test_mapping_routes_reject_ambiguous_or_unbounded_commands_without_writes(client, path, kind):
    from app.db.database import SessionLocal
    from app.models.portfolio import Portfolio, Holding
    if kind == 'duplicate':
        mapping = '{"ticker":"ticker","quantity":"price","quantity":"quantity","average_cost":"average_cost"}'
        expected = 422
    elif kind == 'oversized':
        mapping = json.dumps(BASE) + ' ' * (32 * 1024)
        expected = 413
    else:
        mapping = json.dumps({**BASE, 'quantity': 'private-label-' * 1000})
        expected = 422
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(path, files={
        'file': ('source.csv', b'ticker,quantity,average_cost,price\nSYNTH,3,100,110\n'),
    }, data={'column_mapping': mapping})
    assert response.status_code == expected
    assert len(response.json()['detail']) <= 256
    assert 'private-label-' not in response.json()['detail']
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before
