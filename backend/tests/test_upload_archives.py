"""Workbook archives must be unambiguous and intact before XML/table parsing."""

from io import BytesIO
import struct
import warnings
from zipfile import ZIP_BZIP2, ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest
from openpyxl import Workbook

from app.core.config import settings
from app.core.public_errors import FailureReason
from app.services.upload_file_utils import load_dataframe_from_upload, UploadServiceError


def archive_file(kind=None, *, compression=ZIP_DEFLATED):
    book = Workbook()
    book.active.append(['ticker', 'name', 'quantity', 'average_cost', 'current_price', 'sector'])
    book.active.append(['SYNTH', 'Synthetic holding', 3, 100, 110, 'Technology'])
    original = BytesIO()
    book.save(original)
    book.close()
    output = BytesIO()
    extra_name = {
        'parent': '../private-marker.xml', 'absolute': '/private-marker.xml',
        'backslash': 'customXml\\private-marker.xml', 'empty-part': 'customXml//private-marker.xml',
        'dot-part': 'customXml/./private-marker.xml',
        'drive': 'C:/private-marker.xml',
    }.get(kind, 'customXml/private-marker.xml')
    with ZipFile(original) as source, ZipFile(output, 'w', compression=compression) as target:
        for member in source.infolist():
            target.writestr(member.filename, source.read(member))
        if kind == 'duplicate':
            name = 'xl/worksheets/sheet1.xml'
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', UserWarning)
                target.writestr(name, source.read(name))
        # Even parts ignored by openpyxl must pass archive preflight.
        target.writestr('customXml/', b'')
        target.writestr(extra_name, b'<synthetic>ignored part</synthetic>', compress_type=(
            ZIP_BZIP2 if kind == 'compression' else ZIP_DEFLATED if kind == 'deflate-crc' else ZIP_STORED
        ))
    content = bytearray(output.getvalue())
    if kind in {'crc', 'deflate-crc', 'local-name', 'name-nul', 'encrypted'}:
        with ZipFile(BytesIO(content)) as archive:
            info = archive.getinfo(extra_name)
            offset = info.header_offset
            name_size, extra_size = struct.unpack_from('<HH', content, offset + 26)
            if kind in {'crc', 'deflate-crc'}:
                # Damage payload bits, not DEFLATE's BFINAL flag (which can leave
                # the decoded data and CRC unchanged for this short stream).
                payload_offset = offset + 30 + name_size + extra_size
                content[payload_offset + (2 if kind == 'deflate-crc' else 0)] ^= 0xFF
            elif kind == 'local-name':
                content[offset + 30] = ord('X')
            else:
                central = content.index(b'PK\x01\x02', offset + 30 + name_size + extra_size)
                while content[central + 46:central + 46 + name_size] != extra_name.encode():
                    central = content.index(b'PK\x01\x02', central + 4)
                if kind == 'name-nul':
                    content[offset + 30 + 10] = content[central + 46 + 10] = 0
                else:
                    # Mark both headers encrypted; reject before attempting decryption.
                    struct.pack_into('<H', content, offset + 6, info.flag_bits | 1)
                    struct.pack_into('<H', content, central + 8, info.flag_bits | 1)
    return bytes(content)


BAD_ARCHIVES = [
    'duplicate', 'parent', 'absolute', 'backslash', 'empty-part', 'dot-part',
    'drive', 'crc', 'deflate-crc', 'local-name', 'name-nul', 'encrypted', 'compression',
]


@pytest.mark.parametrize('kind', BAD_ARCHIVES)
def test_bad_archive_fails_before_workbook_or_dataframe_parse(kind, monkeypatch):
    from app.services import upload_file_utils

    def must_not_parse(*args, **kwargs):
        pytest.fail('Invalid archive reached an XML/table parser')

    monkeypatch.setattr(upload_file_utils, 'load_workbook', must_not_parse)
    monkeypatch.setattr(upload_file_utils, 'read_file_as_dataframe', must_not_parse)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.xlsx', archive_file(kind))
    assert error.value.status_code == 422
    assert error.value.detail == FailureReason.FILE_READ.value
    assert 'private-marker' not in error.value.detail


@pytest.mark.parametrize('compression', [ZIP_STORED, ZIP_DEFLATED])
def test_supported_archive_keeps_values_and_accepts_intact_ignored_parts(compression):
    frame = load_dataframe_from_upload('source.xlsx', archive_file(compression=compression))
    assert frame.iloc[0].to_dict() == {
        'ticker': 'SYNTH', 'name': 'Synthetic holding', 'quantity': '3',
        'average_cost': '100', 'current_price': '110', 'sector': 'Technology',
    }


@pytest.mark.parametrize('kind', ['duplicate', 'crc'])
@pytest.mark.parametrize('setting', ['UPLOAD_MAX_EXPANDED_BYTES', 'UPLOAD_MAX_ARCHIVE_MEMBERS'])
def test_archive_resource_limits_take_priority_over_integrity_errors(kind, setting, monkeypatch):
    monkeypatch.setattr(settings, setting, 1)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.xlsx', archive_file(kind))
    assert error.value.status_code == 413


def test_exact_expanded_archive_limit_is_accepted(monkeypatch):
    content = archive_file()
    with ZipFile(BytesIO(content)) as archive:
        size = sum(member.file_size for member in archive.infolist())
    monkeypatch.setattr(settings, 'UPLOAD_MAX_EXPANDED_BYTES', size)
    assert len(load_dataframe_from_upload('source.xlsx', content)) == 1
    monkeypatch.setattr(settings, 'UPLOAD_MAX_EXPANDED_BYTES', size - 1)
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload('source.xlsx', content)
    assert error.value.status_code == 413


@pytest.mark.parametrize('path', [
    '/api/v1/upload/parse', '/api/v1/upload/confirm', '/api/v1/upload/v2/confirm',
    '/api/v1/portfolio/upload', '/api/v1/portfolios/999999/refresh',
])
@pytest.mark.parametrize('kind', ['duplicate', 'crc', 'parent'])
def test_all_upload_routes_reject_bad_archives(client, path, kind):
    from app.db.database import SessionLocal
    from app.models.portfolio import Portfolio, Holding

    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(path, files={'file': ('source.xlsx', archive_file(kind))}, data={
        'column_mapping': '{"ticker":"ticker","quantity":"quantity","average_cost":"average_cost"}',
    })
    assert response.status_code == 422
    assert response.json()['detail'] == FailureReason.FILE_READ.value
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before
