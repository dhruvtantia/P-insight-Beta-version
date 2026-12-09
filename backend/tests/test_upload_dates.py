"""Purchase dates must be valid and unambiguous across CSV/XLSX imports."""
import csv
import json
from datetime import date, datetime, timezone
from io import BytesIO, StringIO

import pytest
from openpyxl import Workbook

from app.db.database import SessionLocal
from app.ingestion.column_detector import detect_columns
from app.ingestion.normalizer import _clean_date, normalize_to_holdings, preview_rows
from app.models.portfolio import Portfolio
from app.services.upload_file_utils import load_dataframe_from_upload
from app.services.upload_v2_service import classify_rows_v2

COLUMNS = ['ticker', 'quantity', 'average_cost', 'purchase_date']


def date_file(extension, value):
    row = ['SYNTH', '3', '100', value]
    output = StringIO(newline='') if extension == 'csv' else BytesIO()
    if extension == 'csv':
        writer = csv.writer(output)
        writer.writerow(COLUMNS)
        writer.writerow(row)
        return output.getvalue().encode()
    book = Workbook()
    book.active.append(COLUMNS)
    book.active.append(row)
    book.save(output)
    book.close()
    return output.getvalue()


@pytest.mark.parametrize('value,expected', [
    ('2024-04-15', '2024-04-15'), ('20240415', '2024-04-15'),
    ('15/04/2024', '2024-04-15'), ('04/15/2024', '2024-04-15'),
    ('15-04-2024', '2024-04-15'), ('04-15-2024', '2024-04-15'),
    ('04/04/2024', '2024-04-04'), ('15 Apr 2024', '2024-04-15'),
    ('15-April-2024', '2024-04-15'), ('April 15, 2024', '2024-04-15'),
    ('2024-02-29', '2024-02-29'), (date(2024, 4, 15), '2024-04-15'),
    (datetime(2024, 4, 15), '2024-04-15'), ('', None), ('N/A', None), ('-', None),
])
def test_purchase_dates_have_csv_xlsx_preview_confirm_parity(value, expected):
    results = []
    for extension in ['csv', 'xlsx']:
        frame = load_dataframe_from_upload(f'source.{extension}', date_file(extension, value))
        mapping = detect_columns(list(frame.columns)).mapping
        preview = preview_rows(frame, mapping)
        legacy, skipped = normalize_to_holdings(frame, mapping)
        v2, rejected, _ = classify_rows_v2(frame, mapping)
        assert not skipped and not rejected
        assert legacy[0].purchase_date == v2[0].purchase_date == expected
        assert preview[0]['purchase_date'] == expected
        results.append(v2[0].model_dump(mode='json'))
    assert results[0] == results[1]


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('value', [
    '03/04/2024', '03-04-2024', 'not-a-date', '2023-02-29', '31/04/2024',
    '2024-13-01', '2024111', '2024-4-3', '2024-04-15 12:30:00',
    '2024-04-15T00:00:00Z', '15/04/24', '45397', 'sensitive-' * 20,
])
def test_invalid_or_ambiguous_dates_are_rejected_without_raw_cell_echo(extension, value, caplog):
    frame = load_dataframe_from_upload(f'source.{extension}', date_file(extension, value))
    mapping = detect_columns(list(frame.columns)).mapping
    with caplog.at_level('DEBUG', logger='app.ingestion.normalizer'):
        preview = preview_rows(frame, mapping)
        legacy, skipped = normalize_to_holdings(frame, mapping)
        v2, rejected, _ = classify_rows_v2(frame, mapping)
    assert legacy == v2 == []
    assert len(skipped) == len(rejected) == 1
    assert 'purchase_date' in preview[0]['_error']
    assert preview[0]['purchase_date'] is None
    assert preview[0]['_errors'] == rejected[0].reasons
    assert value not in caplog.text
    assert value not in json.dumps(preview)


@pytest.mark.parametrize('value', [datetime(2024, 4, 15, 12), datetime(2024, 4, 15, tzinfo=timezone.utc)])
def test_native_datetimes_cannot_silently_discard_time_or_timezone(value):
    assert _clean_date(value) is None


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('path', ['/api/v1/upload/confirm', '/api/v1/upload/v2/confirm', '/api/v1/portfolio/upload'])
def test_ambiguous_date_cannot_create_a_portfolio(client, extension, path):
    files = {'file': (f'source.{extension}', date_file(extension, '03/04/2024'))}
    preview = client.post('/api/v1/upload/parse', files=files)
    assert preview.status_code == 200
    assert preview.json()['rows_invalid'] == 1
    assert preview.json()['rows_valid'] == 0
    with SessionLocal() as db:
        before = db.query(Portfolio).count()
    confirm = client.post(path, files=files, data={
        'column_mapping': json.dumps({field: field for field in COLUMNS}),
    })
    assert confirm.status_code == 422
    with SessionLocal() as db:
        assert db.query(Portfolio).count() == before
