"""Excel display formats cannot silently turn foreign money into INR holdings."""
from datetime import datetime
from io import BytesIO
from zipfile import ZipFile
import re

import pytest
from openpyxl import Workbook
from openpyxl.styles import NamedStyle

from app.db.database import SessionLocal
from app.models.portfolio import Holding, Portfolio
from app.services.upload_file_utils import UploadServiceError, load_dataframe_from_upload
from app.ingestion.column_detector import detect_columns
from app.ingestion.normalizer import normalize_to_holdings, preview_rows


def formatted_workbook(number_format='General', *, bad_dimensions=False, date_format=None):
    book = Workbook()
    sheet = book.active
    sheet.append(['ticker', 'quantity', 'average_cost', 'current_price', 'purchase_date'])
    sheet.append(['SYNTH', 3, 100, 110, datetime(2024, 4, 15)])
    sheet['C2'].number_format = number_format
    if date_format is not None:
        sheet['E2'].number_format = date_format
    output = BytesIO()
    book.save(output)
    book.close()
    content = output.getvalue()
    if bad_dimensions:
        rewritten = BytesIO()
        with ZipFile(BytesIO(content)) as source, ZipFile(rewritten, 'w') as target:
            for member in source.infolist():
                payload = source.read(member.filename)
                if member.filename == 'xl/worksheets/sheet1.xml':
                    payload, changed = re.subn(rb'<dimension ref="[^"]+"\s*/>', b'<dimension ref="A1:A1"/>', payload)
                    assert changed == 1
                target.writestr(member, payload)
        content = rewritten.getvalue()
    return content


@pytest.mark.parametrize('number_format', [
    '$#,##0.00', '"$"#,##0.00', '[$USD-409]#,##0.00', '[$€-407]#,##0.00',
    '0.00" USD"', '"USD"0.00', '"₹"#,##0.00;"$"#,##0.00',
    '0.00%', '0.00,,', '"sensitive private format"0.00', '0' * 129,
])
def test_unsupported_excel_formats_fail_before_dataframe_parse(number_format, monkeypatch):
    from app.services import upload_file_utils
    parsed = []
    def must_not_parse(*args):
        parsed.append(True)
        raise AssertionError('Unsupported formats must fail before dataframe parsing')
    monkeypatch.setattr(upload_file_utils, 'read_file_as_dataframe', must_not_parse)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.xlsx', formatted_workbook(number_format))
    assert error.value.status_code == 422
    assert number_format not in error.value.detail
    assert not parsed
    assert 'Unsupported Excel cell format at C2' in error.value.detail


@pytest.mark.parametrize('number_format', [
    'General', '0', '0.00', '#,##0.00', '0.00E+00',
    '₹#,##0.00', '"₹"#,##0.00', '"INR "#,##0.00', '"Rs. "#,##0.00',
    '[$₹-en-IN]#,##0.00', '[$INR-4009]#,##0.00',
])
def test_supported_numeric_inr_and_native_date_formats_keep_values(number_format):
    frame = load_dataframe_from_upload('source.xlsx', formatted_workbook(number_format))
    mapping = detect_columns(list(frame.columns)).mapping
    preview = preview_rows(frame, mapping)
    holdings, skipped = normalize_to_holdings(frame, mapping)
    assert not skipped
    assert holdings[0].average_cost == preview[0]['average_cost'] == 100
    assert holdings[0].purchase_date == preview[0]['purchase_date'] == '2024-04-15'
    assert holdings[0].currency == 'INR'


def test_incorrect_dimensions_cannot_hide_a_foreign_format():
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.xlsx', formatted_workbook('$0.00', bad_dimensions=True))
    assert error.value.status_code == 422


def test_unused_foreign_style_is_not_an_imported_value():
    book = Workbook()
    book.add_named_style(NamedStyle(name='unused', number_format='$0.00'))
    book.active.append(['ticker', 'quantity', 'average_cost'])
    book.active.append(['SYNTH', 3, 100])
    output = BytesIO()
    book.save(output)
    book.close()
    assert len(load_dataframe_from_upload('source.xlsx', output.getvalue())) == 1


@pytest.mark.parametrize('path', [
    '/api/v1/upload/parse', '/api/v1/upload/confirm', '/api/v1/upload/v2/confirm',
    '/api/v1/portfolio/upload', '/api/v1/portfolios/999999/refresh',
])
def test_unsupported_format_is_rejected_by_every_route_without_mutation(client, path):
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(path, files={'file': ('source.xlsx', formatted_workbook('$0.00'))}, data={
        'column_mapping': '{"ticker":"ticker","quantity":"quantity","average_cost":"average_cost"}',
    })
    assert response.status_code == 422
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before


def test_uncached_formula_does_not_hide_a_foreign_format():
    book = Workbook()
    book.active.append(['ticker', 'quantity', 'average_cost', 'current_price'])
    book.active.append(['SYNTH', 3, 100, '=50+60'])
    book.active['D2'].number_format = '$0.00'
    output = BytesIO()
    book.save(output)
    book.close()
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.xlsx', output.getvalue())
    assert error.value.status_code == 422
    assert 'D2' in error.value.detail


def test_understated_dimensions_do_not_reject_supported_values():
    frame = load_dataframe_from_upload('source.xlsx', formatted_workbook('"₹"#,##0.00', bad_dimensions=True))
    assert list(frame.columns) == ['ticker', 'quantity', 'average_cost', 'current_price', 'purchase_date']
    holdings, skipped = normalize_to_holdings(frame, detect_columns(list(frame.columns)).mapping)
    assert not skipped and holdings[0].average_cost == 100


def test_understated_row_count_is_checked_before_dataframe_parse(monkeypatch):
    from app.core.config import settings
    from app.services import upload_file_utils
    book = Workbook()
    book.active.append(['ticker', 'quantity', 'average_cost'])
    book.active.append(['FIRST', 3, 100])
    book.active.append(['SECOND', 4, 200])
    output = BytesIO()
    book.save(output)
    book.close()
    rewritten = BytesIO()
    with ZipFile(BytesIO(output.getvalue())) as source, ZipFile(rewritten, 'w') as target:
        for member in source.infolist():
            payload = source.read(member.filename)
            if member.filename == 'xl/worksheets/sheet1.xml':
                payload, changed = re.subn(rb'<dimension ref="[^"]+"\s*/>', b'<dimension ref="A1:A1"/>', payload)
                assert changed == 1
            target.writestr(member, payload)
    monkeypatch.setattr(settings, 'UPLOAD_MAX_ROWS', 1)
    parsed = []
    def must_not_parse(*args):
        parsed.append(True)
        raise AssertionError('Actual row limit must be checked before dataframe parsing')
    monkeypatch.setattr(upload_file_utils, 'read_file_as_dataframe', must_not_parse)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.xlsx', rewritten.getvalue())
    assert error.value.status_code == 413
    assert not parsed


@pytest.mark.parametrize('date_format', ['dd/mm/yyyy', 'dd-mm-yyyy', 'dd-mmm-yyyy', 'DD/MM/YYYY'])
def test_common_date_display_formats_do_not_change_native_calendar_date(date_format):
    frame = load_dataframe_from_upload('source.xlsx', formatted_workbook(date_format=date_format))
    mapping = detect_columns(list(frame.columns)).mapping
    holdings, skipped = normalize_to_holdings(frame, mapping)
    assert not skipped
    assert holdings[0].purchase_date == '2024-04-15'


def test_understated_dimensions_do_not_hide_duplicate_headers():
    rewritten = BytesIO()
    with ZipFile(BytesIO(formatted_workbook(bad_dimensions=True))) as source, ZipFile(rewritten, 'w') as target:
        for member in source.infolist():
            payload = source.read(member.filename)
            if member.filename == 'xl/worksheets/sheet1.xml':
                payload = payload.replace(b'<t>current_price</t>', b'<t>average_cost</t>')
            target.writestr(member, payload)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.xlsx', rewritten.getvalue())
    assert error.value.status_code == 422
    assert 'Column names must be unique' in error.value.detail


def test_understated_dimensions_do_not_hide_a_populated_column_without_header():
    book = Workbook()
    book.active.append(['ticker', 'quantity', 'average_cost'])
    book.active.append(['SYNTH', 3, 100, 110])
    output = BytesIO()
    book.save(output)
    book.close()
    rewritten = BytesIO()
    with ZipFile(BytesIO(output.getvalue())) as source, ZipFile(rewritten, 'w') as target:
        for member in source.infolist():
            payload = source.read(member.filename)
            if member.filename == 'xl/worksheets/sheet1.xml':
                payload, changed = re.subn(rb'<dimension ref="[^"]+"\s*/>', b'<dimension ref="A1:A1"/>', payload)
                assert changed == 1
            target.writestr(member, payload)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.xlsx', rewritten.getvalue())
    assert error.value.status_code == 422
    assert error.value.detail == 'Every populated worksheet column must have a header.'
