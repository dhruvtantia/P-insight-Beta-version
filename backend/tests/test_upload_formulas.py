"""XLSX imports require values, not unverified formula caches."""
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import pytest
from openpyxl import Workbook

from app.services.upload_file_utils import load_dataframe_from_upload, UploadServiceError

_NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def formula_file(coordinate='C2', cached=None, kind=None):
    book = Workbook()
    sheet = book.active
    sheet.append(['ticker', 'quantity', 'average_cost', 'current_price', 'notes'])
    sheet.append(['SYNTH', 3, 100, 110, 'ordinary note'])
    sheet[coordinate] = '=100+100'
    output = BytesIO()
    book.save(output)
    book.close()
    rewritten = BytesIO()
    with ZipFile(BytesIO(output.getvalue())) as source, ZipFile(rewritten, 'w') as target:
        for member in source.infolist():
            payload = source.read(member.filename)
            if member.filename == 'xl/worksheets/sheet1.xml':
                root = ET.fromstring(payload)
                cell = root.find(f'.//{_NS}c[@r="{coordinate}"]')
                formula = cell.find(f'{_NS}f')
                if kind:
                    formula.set('t', kind)
                    formula.set('ref', coordinate + ':' + coordinate)
                    if kind == 'shared':
                        formula.set('si', '0')
                value = cell.find(f'{_NS}v')
                if cached is not None:
                    if value is None:
                        value = ET.SubElement(cell, f'{_NS}v')
                    value.text = str(cached)
                    if isinstance(cached, str):
                        cell.set('t', 'str')
                payload = ET.tostring(root)
            target.writestr(member, payload)
    return rewritten.getvalue()


@pytest.mark.parametrize('coordinate', ['A1', 'A2', 'B2', 'C2', 'D2', 'E2'])
@pytest.mark.parametrize('cached', [None, 999])
def test_formulas_in_headers_or_data_are_rejected_before_dataframe_parse(coordinate, cached, monkeypatch):
    from app.services import upload_file_utils
    parsed = []
    def must_not_parse(*args):
        parsed.append(True)
        raise AssertionError('Formula must fail before dataframe parsing')
    monkeypatch.setattr(upload_file_utils, 'read_file_as_dataframe', must_not_parse)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.xlsx', formula_file(coordinate, cached))
    assert error.value.status_code == 422
    assert f'Excel formulas are not supported at {coordinate}.' in error.value.detail
    assert '=100+100' not in error.value.detail
    assert not parsed


@pytest.mark.parametrize('kind', ['array', 'shared'])
def test_array_and_shared_formula_markers_are_not_treated_as_values(kind):
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.xlsx', formula_file(kind=kind, cached=999))
    assert error.value.status_code == 422
    assert 'Excel formulas are not supported at C2.' in error.value.detail


def test_literal_equals_text_is_preserved_without_execution():
    book = Workbook()
    book.active.append(['ticker', 'quantity', 'average_cost', 'notes'])
    book.active.append(['SYNTH', 3, 100, '=literal annotation'])
    book.active['D2'].data_type = 's'
    output = BytesIO()
    book.save(output)
    book.close()
    frame = load_dataframe_from_upload('source.xlsx', output.getvalue())
    assert frame.iloc[0]['notes'] == '=literal annotation'


@pytest.mark.parametrize('path', [
    '/api/v1/upload/parse', '/api/v1/upload/confirm', '/api/v1/upload/v2/confirm',
    '/api/v1/portfolio/upload', '/api/v1/portfolios/999999/refresh',
])
def test_all_routes_reject_unmapped_formula_without_writing(client, path):
    from app.db.database import SessionLocal
    from app.models.portfolio import Portfolio, Holding
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(path, files={'file': ('source.xlsx', formula_file('E2', cached=999))}, data={
        'column_mapping': '{"ticker":"ticker","quantity":"quantity","average_cost":"average_cost"}',
    })
    assert response.status_code == 422
    assert 'Excel formulas are not supported at E2.' in response.json()['detail']
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before


@pytest.mark.parametrize('coordinate,setting,limit', [('D5', 'UPLOAD_MAX_ROWS', 2), ('G2', 'UPLOAD_MAX_COLUMNS', 5)])
def test_hidden_sparse_formula_cannot_bypass_actual_table_limits(coordinate, setting, limit, monkeypatch):
    from app.core.config import settings
    from app.services import upload_file_utils
    rewritten = BytesIO()
    with ZipFile(BytesIO(formula_file(coordinate))) as source, ZipFile(rewritten, 'w') as target:
        for member in source.infolist():
            payload = source.read(member.filename)
            if member.filename == 'xl/worksheets/sheet1.xml':
                root = ET.fromstring(payload)
                root.find(f'{_NS}dimension').set('ref', 'A1:E2')
                payload = ET.tostring(root)
            target.writestr(member, payload)
    monkeypatch.setattr(settings, setting, limit)
    parsed = []
    def must_not_parse(*args):
        parsed.append(True)
        raise AssertionError('Sparse coordinates must be rejected before dataframe parsing')
    monkeypatch.setattr(upload_file_utils, 'read_file_as_dataframe', must_not_parse)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.xlsx', rewritten.getvalue())
    assert error.value.status_code == 413
    assert not parsed
