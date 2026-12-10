"""Mapped text must fit persistence and remain bounded in preview/errors."""
import csv
from io import BytesIO, StringIO

import pytest
from openpyxl import Workbook

from app.ingestion.normalizer import classify_import_row, normalize_to_holdings, preview_rows
from app.ingestion.column_detector import detect_columns
from app.services.upload_file_utils import load_dataframe_from_upload, UploadServiceError
from app.services.upload_v2_service import classify_rows_v2

LIMITS = {'ticker': 20, 'name': 150, 'sector': 100, 'industry': 150, 'notes': 2000}


def text_file(extension, field, value):
    row = {'ticker': 'SYNTH', 'quantity': '3', 'average_cost': '100', field: value}
    if extension == 'csv':
        output = StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(row)
        writer.writerow(row.values())
        return output.getvalue().encode()
    book = Workbook()
    book.active.append(list(row))
    book.active.append(list(row.values()))
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('field,limit', LIMITS.items())
def test_oversized_text_is_rejected_and_not_echoed_in_canonical_preview(extension, field, limit):
    value = 'x' * (limit + 1)
    frame = load_dataframe_from_upload(f'source.{extension}', text_file(extension, field, value))
    mapping = detect_columns(list(frame.columns)).mapping
    preview = preview_rows(frame, mapping)
    legacy, skipped = normalize_to_holdings(frame, mapping)
    v2, rejected, _ = classify_rows_v2(frame, mapping)
    assert legacy == v2 == []
    assert len(skipped) == len(rejected) == 1
    assert field in preview[0]['_error']
    assert preview[0][field] is None
    assert preview[0]['_errors'] == rejected[0].reasons
    assert len(skipped[0]['raw_ticker'] or '') <= 64


@pytest.mark.parametrize('field,limit', LIMITS.items())
def test_exact_text_boundary_preserves_full_value_in_csv_and_xlsx(field, limit):
    for extension in ['csv', 'xlsx']:
        frame = load_dataframe_from_upload(f'source.{extension}', text_file(extension, field, 'x' * limit))
        holdings, skipped = normalize_to_holdings(frame, detect_columns(list(frame.columns)).mapping)
        assert not skipped
        expected = 'X' * limit if field == 'ticker' else 'x' * limit
        assert getattr(holdings[0], field) == expected


def test_native_nul_text_is_a_row_error_without_echo():
    import pandas as pd
    row = pd.Series({'ticker': 'SYNTH', 'quantity': '3', 'average_cost': '100', 'notes': 'before\x00after'})
    result = classify_import_row(row, {field: field for field in row.index})
    assert result.holding is None
    assert 'notes' in result.preview()['_error']
    assert result.preview()['notes'] is None


def test_csv_nul_cannot_be_silently_removed_by_dataframe_parser():
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.csv', b'ticker,quantity,average_cost\nTC\x00S,3,100\n')
    assert error.value.status_code == 422


@pytest.mark.parametrize('path', [
    '/api/v1/upload/parse', '/api/v1/upload/confirm', '/api/v1/upload/v2/confirm',
    '/api/v1/portfolio/upload', '/api/v1/portfolios/999999/refresh',
])
def test_nul_is_rejected_by_all_routes_without_persistence(client, path):
    from app.db.database import SessionLocal
    from app.models.portfolio import Portfolio, Holding
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(path, files={
        'file': ('source.csv', b'ticker,quantity,average_cost\nTC\x00S,3,100\n'),
    }, data={'column_mapping': '{"ticker":"ticker","quantity":"quantity","average_cost":"average_cost"}'})
    assert response.status_code == 422
    assert response.json()['detail'] == 'Upload contains unsupported NUL characters.'
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before


def test_legacy_skipped_ticker_label_is_bounded_like_v2():
    frame = load_dataframe_from_upload('source.csv', text_file('csv', 'ticker', 'x' * 2000))
    mapping = detect_columns(list(frame.columns)).mapping
    holdings, skipped = normalize_to_holdings(frame, mapping)
    assert not holdings
    assert len(skipped[0]['raw_ticker']) == 64
    assert len(skipped[0]['error']) < 256


def test_nul_does_not_bypass_existing_csv_resource_limit_priority(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, 'UPLOAD_MAX_ROWS', 1)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.csv', b'ticker,quantity,average_cost\nTC\x00S,3,100\nNEXT,3,100\n')
    assert error.value.status_code == 413
