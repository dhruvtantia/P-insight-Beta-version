"""Raw worksheet checks precede openpyxl allocation/conversion."""
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import pytest

from app.services.upload_file_utils import load_dataframe_from_upload, UploadServiceError
from tests.test_upload_archives import archive_file

_NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def rewrite_member(member_name, transform):
    out = BytesIO()
    with ZipFile(BytesIO(archive_file())) as source, ZipFile(out, 'w') as target:
        for member in source.infolist():
            payload = source.read(member)
            if member.filename == member_name:
                payload = transform(payload)
            target.writestr(member, payload)
    return out.getvalue()


def worksheet_case(kind):
    def transform(payload):
        if kind == 'entity':
            return b'<!DOCTYPE worksheet [<!ENTITY boom "private-entity">]>' + payload
        root = ET.fromstring(payload)
        data = root.find(_NS + 'sheetData')
        row = data.findall(_NS + 'row')[1]
        cell = row.findall(_NS + 'c')[3]
        if kind == 'wide':
            cell.set('r', 'ZZZ2')
        elif kind == 'far-row':
            row.set('r', '999999999')
        elif kind == 'cell-row-mismatch':
            cell.set('r', 'D3')
        elif kind == 'duplicate-cell':
            row.append(ET.fromstring(ET.tostring(cell)))
        elif kind == 'duplicate-row':
            data.append(ET.fromstring(ET.tostring(row)))
        elif kind == 'reordered-cell':
            row.insert(0, row[-1])
        elif kind in ('precision', 'large-integer'):
            cell.find(_NS + 'v').text = '100.000000000000001' if kind == 'precision' else '9007199254740993'
        elif kind == 'column-style':
            cols = ET.SubElement(root, _NS + 'cols')
            ET.SubElement(cols, _NS + 'col', min='1', max='6', style='1')
        elif kind == 'row-style':
            row.set('s', '1')
        elif kind == 'conditional':
            ET.SubElement(root, _NS + 'conditionalFormatting', sqref='D2')
        elif kind == 'merged':
            ET.SubElement(root, _NS + 'mergeCells')
        return ET.tostring(root)
    return rewrite_member('xl/worksheets/sheet1.xml', transform)


@pytest.mark.parametrize('kind,status', [
    ('wide', 413), ('far-row', 413), ('cell-row-mismatch', 422),
    ('duplicate-cell', 422), ('duplicate-row', 422), ('reordered-cell', 422),
    ('precision', 422), ('large-integer', 422), ('entity', 422),
    ('column-style', 422), ('row-style', 422), ('conditional', 422), ('merged', 422),
])
def test_unsupported_raw_worksheet_fails_before_openpyxl(kind, status, monkeypatch):
    from app.services import upload_file_utils
    def must_not_parse(*args, **kwargs):
        pytest.fail('Invalid raw worksheet reached openpyxl')
    monkeypatch.setattr(upload_file_utils, 'load_workbook', must_not_parse)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('synthetic.xlsx', worksheet_case(kind))
    assert error.value.status_code == status
    assert 'private-entity' not in error.value.detail


def test_xml_complexity_limits_apply_to_ignored_package_parts(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, 'UPLOAD_MAX_XML_DEPTH', 8, raising=False)
    content = rewrite_member('customXml/private-marker.xml', lambda _: b'<a>' * 9 + b'</a>' * 9)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('synthetic.xlsx', content)
    assert error.value.status_code == 413


def test_default_style_cannot_hide_a_currency_format():
    def transform(payload):
        root = ET.fromstring(payload)
        root.find(_NS + 'cellStyleXfs').find(_NS + 'xf').set('numFmtId', '164')
        return ET.tostring(root)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('synthetic.xlsx', rewrite_member('xl/styles.xml', transform))
    assert error.value.status_code == 422


def test_external_relationships_are_not_part_of_values_only_import():
    def transform(payload):
        root = ET.fromstring(payload)
        root[0].set('TargetMode', 'External')
        root[0].set('Target', 'https://private.example.invalid/linked-sheet')
        return ET.tostring(root)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('synthetic.xlsx', rewrite_member('xl/_rels/workbook.xml.rels', transform))
    assert error.value.status_code == 422
    assert 'private.example' not in error.value.detail


@pytest.mark.parametrize('value', ['60', '45397.0000000001', '45397.5'])
def test_native_date_serials_never_discard_fictitious_date_or_fractional_time(value):
    from openpyxl import Workbook
    from datetime import datetime
    book = Workbook()
    book.active.append(['ticker', 'quantity', 'average_cost', 'purchase_date'])
    book.active.append(['SYNTH', 3, 100, datetime(2024, 4, 15)])
    out = BytesIO()
    book.save(out)
    book.close()
    rewritten = BytesIO()
    with ZipFile(out) as source, ZipFile(rewritten, 'w') as target:
        for member in source.infolist():
            payload = source.read(member)
            if member.filename == 'xl/worksheets/sheet1.xml':
                root = ET.fromstring(payload)
                root.find(f'.//{_NS}c[@r="D2"]/{_NS}v').text = value
                payload = ET.tostring(root)
            target.writestr(member, payload)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('synthetic.xlsx', rewritten.getvalue())
    assert error.value.status_code == 422


@pytest.mark.parametrize('value', ['2024-04-15T00:00:00.0000001', '2024-04-15T00:00:00Z'])
def test_native_iso_dates_do_not_lose_submicrosecond_or_timezone_details(value):
    def transform(payload):
        root = ET.fromstring(payload)
        cell = root.find(f'.//{_NS}c[@r="D2"]')
        cell.set('t', 'd')
        cell.find(_NS + 'v').text = value
        return ET.tostring(root)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('synthetic.xlsx', rewrite_member('xl/worksheets/sheet1.xml', transform))
    assert error.value.status_code == 422


def relocated_worksheet(part, *, value='100', invalid_root=False, absolute_target=True):
    """OPC relationships can locate a worksheet outside xl/worksheets/*.xml."""
    from openpyxl import Workbook
    from posixpath import relpath

    book = Workbook()
    book.active.append(['ticker', 'quantity', 'average_cost'])
    book.active.append(['SYNTH', 3, 100])
    original = BytesIO()
    book.save(original)
    book.close()
    output = BytesIO()
    with ZipFile(original) as source, ZipFile(output, 'w') as target:
        for member in source.infolist():
            payload = source.read(member)
            name = member.filename
            if name == 'xl/worksheets/sheet1.xml':
                root = ET.fromstring(payload)
                root.find(f'.//{_NS}c[@r="C2"]/{_NS}v').text = value
                if invalid_root:
                    root.tag = _NS + 'unrelated'
                payload = ET.tostring(root)
                name = part
            elif name == 'xl/_rels/workbook.xml.rels':
                root = ET.fromstring(payload)
                for relation in root:
                    if relation.get('Type', '').endswith('/worksheet'):
                        relation.set('Target', '/' + part if absolute_target else relpath(part, 'xl'))
                payload = ET.tostring(root)
            elif name == '[Content_Types].xml':
                root = ET.fromstring(payload)
                for entry in root:
                    if entry.get('PartName') == '/xl/worksheets/sheet1.xml':
                        entry.set('PartName', '/' + part)
                payload = ET.tostring(root)
            target.writestr(name, payload)
    return output.getvalue()


@pytest.mark.parametrize('part', ['xl/custom/positions.xml', 'xl/custom/positions.bin'])
@pytest.mark.parametrize('absolute_target', [True, False])
def test_relationship_located_worksheet_keeps_supported_exact_values(part, absolute_target):
    frame = load_dataframe_from_upload('synthetic.xlsx', relocated_worksheet(part, absolute_target=absolute_target))
    assert frame.loc[0, 'average_cost'] == '100'


@pytest.mark.parametrize('part', ['xl/custom/positions.xml', 'xl/custom/positions.bin'])
@pytest.mark.parametrize('absolute_target', [True, False])
def test_relationship_located_worksheet_cannot_bypass_raw_precision_guard(part, absolute_target, monkeypatch):
    from app.services import upload_file_utils

    def must_not_parse(*args, **kwargs):
        pytest.fail('A lossy worksheet value reached the workbook reader')

    monkeypatch.setattr(upload_file_utils, 'load_workbook', must_not_parse)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload(
            'synthetic.xlsx', relocated_worksheet(part, value='100.000000000000001', absolute_target=absolute_target),
        )
    assert error.value.status_code == 422


def test_relationship_located_worksheet_requires_a_worksheet_root(monkeypatch):
    from app.services import upload_file_utils

    def must_not_parse(*args, **kwargs):
        pytest.fail('Malformed worksheet structure reached the workbook reader')

    monkeypatch.setattr(upload_file_utils, 'load_workbook', must_not_parse)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload(
            'synthetic.xlsx', relocated_worksheet('xl/custom/positions.xml', invalid_root=True),
        )
    assert error.value.status_code == 422


@pytest.mark.parametrize('part', ['xl/custom/positions.rels', 'xl/custom/positions.RELS'])
def test_worksheet_cannot_alias_a_reserved_relationship_part(part, monkeypatch):
    from app.services import upload_file_utils

    def must_not_parse(*args, **kwargs):
        pytest.fail('A worksheet using a reserved relationship part reached the workbook reader')

    monkeypatch.setattr(upload_file_utils, 'load_workbook', must_not_parse)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('synthetic.xlsx', relocated_worksheet(part))
    assert error.value.status_code == 422
