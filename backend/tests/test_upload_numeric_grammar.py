"""INR-only imports must not silently reinterpret source numeric cells."""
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

COLUMNS = ['ticker', 'quantity', 'average_cost', 'current_price']


def file_bytes(extension, field, value):
    row = dict(ticker='SYNTH', quantity='3', average_cost='100', current_price='110')
    row[field] = value
    if extension == 'csv':
        output = StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(COLUMNS)
        writer.writerow([row[column] for column in COLUMNS])
        return output.getvalue().encode()
    workbook = Workbook()
    workbook.active.append(COLUMNS)
    workbook.active.append([row[column] for column in COLUMNS])
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('field', ['quantity', 'average_cost', 'current_price'])
@pytest.mark.parametrize('value', [
    '$100', '€100', '£100', '100 USD', '100 INR', '100 shares',
    '1_000', '12,34', '1,,000', '1 000', '1e-400', '１００',
])
def test_ambiguous_numeric_cells_are_row_errors_in_all_classifiers(extension, field, value):
    dataframe = load_dataframe_from_upload(f'portfolio.{extension}', file_bytes(extension, field, value))
    mapping = detect_columns(list(dataframe.columns)).mapping
    preview = preview_rows(dataframe, mapping)
    legacy, skipped = normalize_to_holdings(dataframe, mapping)
    v2, rejected, _ = classify_rows_v2(dataframe, mapping)
    assert legacy == v2 == []
    assert len(skipped) == len(rejected) == 1
    assert f'invalid {field}' in preview[0]['_errors']
    assert preview[0]['_errors'] == rejected[0].reasons


@pytest.mark.parametrize('field', ['average_cost', 'current_price'])
@pytest.mark.parametrize('value,expected', [
    ('1000.25', 1000.25), ('₹1,23,456.78', 123456.78), ('Rs. 1,234.50', 1234.5),
    ('INR 1,234,567.25', 1234567.25), ('  +1.25e3  ', 1250), ('.25', .25),
])
def test_explicit_inr_and_plain_numbers_keep_csv_xlsx_parity(field, value, expected):
    results = []
    for extension in ['csv', 'xlsx']:
        dataframe = load_dataframe_from_upload(f'portfolio.{extension}', file_bytes(extension, field, value))
        mapping = detect_columns(list(dataframe.columns)).mapping
        preview = preview_rows(dataframe, mapping)
        legacy, skipped = normalize_to_holdings(dataframe, mapping)
        v2, rejected, _ = classify_rows_v2(dataframe, mapping)
        assert not skipped and not rejected
        assert getattr(legacy[0], field) == getattr(v2[0], field) == expected
        assert preview[0][field] == expected
        results.append(v2[0].model_dump(mode='json'))
    assert results[0] == results[1]


@pytest.mark.parametrize('value', ['₹3', 'Rs. 3', 'INR 3'])
def test_quantity_never_accepts_a_currency_prefix(value):
    dataframe = load_dataframe_from_upload('portfolio.csv', file_bytes('csv', 'quantity', value))
    preview = preview_rows(dataframe, detect_columns(list(dataframe.columns)).mapping)
    assert 'invalid quantity' in preview[0]['_errors']


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('path', ['/api/v1/upload/confirm', '/api/v1/upload/v2/confirm', '/api/v1/portfolio/upload'])
def test_invalid_currency_cannot_create_a_portfolio(client, extension, path):
    files = {'file': (f'portfolio.{extension}', file_bytes(extension, 'average_cost', '$100'))}
    preview = client.post('/api/v1/upload/parse', files=files)
    assert preview.status_code == 200
    assert preview.json()['rows_invalid'] == 1
    assert preview.json()['rows_valid'] == 0
    with SessionLocal() as db:
        before = db.query(Portfolio).count()
    response = client.post(path, files=files, data={
        'column_mapping': json.dumps({column: column for column in COLUMNS}),
    })
    assert response.status_code == 422
    with SessionLocal() as db:
        assert db.query(Portfolio).count() == before


@pytest.mark.parametrize('value', [True, False, 10 ** 10000, '1' * 129, '1e' + '9' * 120],
                         ids=['true', 'false', 'huge-integer', 'long-number', 'huge-exponent'])
def test_numeric_conversion_is_bounded_and_never_treats_booleans_as_quantities(value):
    from app.ingestion.numeric import parse_numeric
    assert parse_numeric(value) is None
