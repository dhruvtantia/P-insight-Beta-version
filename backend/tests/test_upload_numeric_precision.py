"""Import conversion must not silently change the declared decimal value."""
from decimal import Decimal

import pytest

from app.ingestion.numeric import parse_numeric
from app.ingestion.normalizer import preview_rows, normalize_to_holdings
from app.ingestion.column_detector import detect_columns
from app.services.upload_file_utils import load_dataframe_from_upload
from app.services.upload_v2_service import classify_rows_v2
from tests.test_upload_numeric_grammar import file_bytes


@pytest.mark.parametrize('value', [
    '9007199254740993', '100.000000000000001', '0.10000000000000001',
    '123456789012345.6789', '1.234567890123456789e10', '1000000000000000100', '1e300',
])
@pytest.mark.parametrize('field', ['quantity', 'average_cost', 'current_price'])
@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
def test_decimal_text_that_changes_when_converted_is_rejected(value, field, extension):
    frame = load_dataframe_from_upload(f'source.{extension}', file_bytes(extension, field, value))
    mapping = detect_columns(list(frame.columns)).mapping
    preview = preview_rows(frame, mapping)
    legacy, skipped = normalize_to_holdings(frame, mapping)
    accepted, rejected, _ = classify_rows_v2(frame, mapping)
    assert legacy == accepted == []
    assert len(skipped) == len(rejected) == 1
    assert f'invalid {field}' in preview[0]['_errors']
    assert preview[0][field] is None
    assert preview[0]['_errors'] == rejected[0].reasons
    assert value not in preview[0]['_error']


@pytest.mark.parametrize('value', ['0.1', '0.125', '1234.56', '9007199254740992', '1e20', '0.10000000000000000'])
def test_decimal_round_trip_values_keep_their_declared_value(value):
    result = parse_numeric(value)
    assert result is not None
    assert Decimal(str(result)) == Decimal(value)


@pytest.mark.parametrize('value', [9007199254740993, Decimal('0.10000000000000001')])
def test_direct_native_numeric_callers_also_cannot_silently_round(value):
    assert parse_numeric(value) is None


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('path', ['/api/v1/upload/confirm', '/api/v1/upload/v2/confirm', '/api/v1/portfolio/upload'])
def test_lossy_price_cannot_create_a_portfolio(client, extension, path):
    import json
    from app.db.database import SessionLocal
    from app.models.portfolio import Portfolio, Holding
    files = {'file': (f'source.{extension}', file_bytes(extension, 'average_cost', '100.000000000000001'))}
    preview = client.post('/api/v1/upload/parse', files=files)
    assert preview.status_code == 200
    assert (preview.json()['rows_valid'], preview.json()['rows_invalid']) == (0, 1)
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(path, files=files, data={
        'column_mapping': json.dumps(preview.json()['detected_mapping']),
    })
    assert response.status_code == 422
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before
