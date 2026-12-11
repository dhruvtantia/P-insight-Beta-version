"""Explicit source currency metadata must not be silently discarded."""
import csv
import json
from io import BytesIO, StringIO

import pytest
from openpyxl import Workbook

from app.db.database import SessionLocal
from app.ingestion.column_detector import detect_columns
from app.ingestion.normalizer import normalize_to_holdings, preview_rows
from app.models.portfolio import Portfolio
from app.services.upload_file_utils import load_dataframe_from_upload
from app.services.upload_v2_service import classify_rows_v2


def currency_file(extension, *, column='Currency', value='USD', price_header='average_cost'):
    columns = ['ticker', 'quantity', price_header, column]
    row = ['SYNTH', '3', '100', value]
    if extension == 'csv':
        output = StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(columns)
        writer.writerow(row)
        return output.getvalue().encode()
    book = Workbook()
    book.active.append(columns)
    book.active.append(row)
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('column', ['Currency', 'currency_code', 'Price Currency', 'Cost Currency', 'Quote Currency'])
@pytest.mark.parametrize('value', ['USD', 'EUR', 'not-a-currency'])
def test_explicit_non_inr_currency_is_rejected_even_if_not_mapped(extension, column, value):
    frame = load_dataframe_from_upload(f'source.{extension}', currency_file(extension, column=column, value=value))
    # Custom mappings cannot bypass the raw table's explicit currency declaration.
    mapping = {'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost'}
    preview = preview_rows(frame, mapping)
    legacy, skipped = normalize_to_holdings(frame, mapping)
    v2, rejected, _ = classify_rows_v2(frame, mapping)
    assert legacy == v2 == []
    assert len(skipped) == len(rejected) == 1
    assert 'currency' in preview[0]['_error']
    assert preview[0]['_errors'] == rejected[0].reasons
    assert value not in json.dumps(rejected[0].reasons)


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('header', ['Average Cost (USD)', 'average_cost [EUR]', 'Average Cost ($)', 'Average Cost (GBP/share)', 'Average Cost (USD) (INR)', 'Average Cost (USD per share)'])
def test_foreign_price_header_is_not_treated_as_inr(extension, header):
    frame = load_dataframe_from_upload(f'source.{extension}', currency_file(extension, value='INR', price_header=header))
    mapping = detect_columns(list(frame.columns)).mapping
    assert mapping['average_cost'] == header
    assert 'currency' in preview_rows(frame, mapping)[0]['_error']
    legacy, skipped = normalize_to_holdings(frame, mapping)
    v2, rejected, _ = classify_rows_v2(frame, mapping)
    assert legacy == v2 == []
    assert len(skipped) == len(rejected) == 1


@pytest.mark.parametrize('value', ['', 'INR', ' inr ', '₹', 'Rs.'])
@pytest.mark.parametrize('header', ['average_cost', 'Average Cost (INR)', 'Average Cost (NSE)', 'Average Cost (₹)', 'Average Cost (INR/share)'])
@pytest.mark.parametrize('column', ['Currency', 'Price Currency', 'Cost Currency'])
def test_inr_declarations_and_absent_values_keep_csv_xlsx_parity(value, header, column):
    results = []
    for extension in ['csv', 'xlsx']:
        frame = load_dataframe_from_upload(f'source.{extension}', currency_file(extension, column=column, value=value, price_header=header))
        mapping = detect_columns(list(frame.columns)).mapping
        legacy, skipped = normalize_to_holdings(frame, mapping)
        v2, rejected, _ = classify_rows_v2(frame, mapping)
        assert not skipped and not rejected
        assert legacy[0].currency == v2[0].currency == 'INR'
        assert legacy[0].average_cost == v2[0].average_cost == 100
        results.append(v2[0].model_dump(mode='json'))
    assert results[0] == results[1]


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('path', ['/api/v1/upload/confirm', '/api/v1/upload/v2/confirm', '/api/v1/portfolio/upload'])
def test_non_inr_declaration_cannot_create_portfolio(client, extension, path):
    files = {'file': (f'source.{extension}', currency_file(extension))}
    mapping = {'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost'}
    preview = client.post('/api/v1/upload/parse', files=files, data={'column_mapping': json.dumps(mapping)})
    assert preview.status_code == 200
    assert (preview.json()['rows_valid'], preview.json()['rows_invalid']) == (0, 1)
    with SessionLocal() as db:
        before = db.query(Portfolio).count()
    confirm = client.post(path, files=files, data={'column_mapping': json.dumps(mapping)})
    assert confirm.status_code == 422
    with SessionLocal() as db:
        assert db.query(Portfolio).count() == before


def test_conflicting_declarations_and_multiple_header_annotations_fail_closed():
    import pandas as pd
    frame = pd.DataFrame([{'ticker': 'SYNTH', 'quantity': '3', 'average_cost': '100',
                           'Currency': 'INR', 'Quote Currency': 'USD'}])
    mapping = {'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost'}
    assert 'currency' in preview_rows(frame, mapping)[0]['_error']


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
def test_header_length_boundary_precedes_dataframe_parsing(extension, monkeypatch):
    from app.core.config import settings
    from app.services import upload_file_utils
    from app.services.upload_file_utils import UploadServiceError
    monkeypatch.setattr(settings, 'UPLOAD_MAX_HEADER_CHARACTERS', 16)
    exact = currency_file(extension, column='x' * 16, value='ordinary metadata')
    assert len(load_dataframe_from_upload(f'source.{extension}', exact).columns[-1]) == 16
    def must_not_parse(*args):
        raise AssertionError('Oversized headers must fail before dataframe parsing')
    monkeypatch.setattr(upload_file_utils, 'read_file_as_dataframe', must_not_parse)
    oversized = currency_file(extension, column='x' * 17, value='ordinary metadata')
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload(f'source.{extension}', oversized)
    assert error.value.status_code == 413
    assert error.value.detail == 'Upload exceeds the column-name length limit.'


@pytest.mark.parametrize('field', ['average_cost', 'current_price'])
def test_custom_mapped_price_headers_cannot_hide_foreign_currency(field):
    import pandas as pd
    frame = pd.DataFrame([{'ticker': 'SYNTH', 'quantity': '3', 'average_cost': '100', 'External [USD]': '110'}])
    mapping = {'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost', field: 'External [USD]'}
    assert 'currency' in preview_rows(frame, mapping)[0]['_error']
    accepted, rejected, _ = classify_rows_v2(frame, mapping)
    assert not accepted and len(rejected) == 1


def test_mixed_currency_rows_have_honest_preview_confirm_counts(client, monkeypatch):
    import app.api.v1.endpoints.upload as upload_endpoint
    async def no_background(*args, **kwargs):
        return None
    monkeypatch.setattr(upload_endpoint, 'run_background_enrichment', no_background)
    files = {'file': ('source.csv', b'ticker,quantity,average_cost,Currency\nGOOD,3,100,INR\nBAD,3,100,USD\n')}
    preview = client.post('/api/v1/upload/parse', files=files)
    assert preview.status_code == 200
    result = preview.json()
    assert (result['rows_valid'], result['rows_invalid']) == (1, 1)
    confirmed = client.post('/api/v1/upload/v2/confirm', files=files, data={
        'column_mapping': json.dumps(result['detected_mapping']),
        'source_digest': result['source_digest'], 'import_command_id': result['import_command_id'],
    })
    assert confirmed.status_code == 200
    assert (confirmed.json()['rows_valid'], confirmed.json()['rows_invalid']) == (1, 1)


@pytest.mark.parametrize('path', [
    '/api/v1/upload/parse', '/api/v1/upload/confirm', '/api/v1/upload/v2/confirm',
    '/api/v1/portfolio/upload', '/api/v1/portfolios/999999/refresh',
])
def test_header_length_cap_is_shared_by_every_upload_route(client, monkeypatch, path):
    from app.core.config import settings
    from app.models.portfolio import Holding
    monkeypatch.setattr(settings, 'UPLOAD_MAX_HEADER_CHARACTERS', 16)
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(path, files={
        'file': ('source.csv', currency_file('csv', column='x' * 17)),
    }, data={'column_mapping': '{"ticker":"ticker","quantity":"quantity","average_cost":"average_cost"}'})
    assert response.status_code == 413
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('header', [
    'Average Cost (USD (INR))', 'Average Cost [USD [INR]]',
    'Average Cost (USD', 'Average Cost [USD) (INR]',
])
def test_malformed_annotations_cannot_hide_currency_metadata(extension, header):
    frame = load_dataframe_from_upload(f'source.{extension}', currency_file(extension, value='INR', price_header=header))
    mapping = detect_columns(list(frame.columns)).mapping
    assert mapping['average_cost'] == header
    assert 'currency' in preview_rows(frame, mapping)[0]['_error']
    accepted, rejected, _ = classify_rows_v2(frame, mapping)
    assert not accepted and len(rejected) == 1
