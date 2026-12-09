"""Shared byte limits and compatibility upload boundaries."""

import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from app.core.config import settings
from app.db.database import SessionLocal
from app.models.portfolio import Holding, Portfolio
from app.services.upload_file_utils import (
    UploadServiceError, load_dataframe_from_upload, read_bounded_upload,
)


CSV = b"ticker,name,quantity,average_cost\nTCS,Test holding,1,100\n"
TWO_ROWS_CSV = CSV + b"INFY,Second holding,2,200\n"
MAPPING = json.dumps({
    "ticker": "ticker", "name": "name", "quantity": "quantity",
    "average_cost": "average_cost",
})


@pytest.mark.parametrize("path", [
    "/api/v1/upload/parse",
    "/api/v1/upload/confirm",
    "/api/v1/upload/v2/confirm",
    "/api/v1/portfolio/upload",
    "/api/v1/portfolios/999999/refresh",
])
def test_every_upload_route_rejects_over_limit_before_persisting(client, monkeypatch, path):
    monkeypatch.setattr(settings, "UPLOAD_MAX_FILE_BYTES", len(CSV) - 1)
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(
        path,
        files={"file": ("portfolio.csv", CSV, "text/csv")},
        data={"column_mapping": MAPPING},
    )
    assert response.status_code == 413
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before


def test_file_exactly_at_byte_limit_can_be_parsed(client, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_MAX_FILE_BYTES", len(CSV))
    response = client.post(
        "/api/v1/upload/parse",
        files={"file": ("portfolio.csv", CSV, "text/csv")},
    )
    assert response.status_code == 200
    assert response.json()["row_count"] == 1


def test_direct_loader_cannot_bypass_byte_limit(monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_MAX_FILE_BYTES", len(CSV) - 1)
    with pytest.raises(UploadServiceError) as exc:
        load_dataframe_from_upload("portfolio.csv", CSV)
    assert exc.value.status_code == 413


def _workbook_bytes(*, rows=1, sheets=1):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["ticker", "quantity", "average_cost"])
    for number in range(rows):
        sheet.append([f"TEST{number}", 1, 100])
    for number in range(sheets - 1):
        workbook.create_sheet(f"Extra {number}")
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


@pytest.mark.parametrize("path", [
    "/api/v1/upload/parse",
    "/api/v1/upload/confirm",
    "/api/v1/upload/v2/confirm",
])
def test_csv_row_cap_applies_to_preview_and_confirm(client, monkeypatch, path):
    monkeypatch.setattr(settings, "UPLOAD_MAX_ROWS", 1)
    response = client.post(
        path,
        files={"file": ("portfolio.csv", TWO_ROWS_CSV, "text/csv")},
        data={"column_mapping": MAPPING},
    )
    assert response.status_code == 413


@pytest.mark.parametrize("setting,limit", [
    ("UPLOAD_MAX_COLUMNS", 3),
    ("UPLOAD_MAX_CELLS", 3),
])
def test_csv_columns_and_cells_are_bounded(monkeypatch, setting, limit):
    monkeypatch.setattr(settings, setting, limit)
    with pytest.raises(UploadServiceError) as exc:
        load_dataframe_from_upload("portfolio.csv", CSV)
    assert exc.value.status_code == 413


@pytest.mark.parametrize("setting,limit,content", [
    ("UPLOAD_MAX_ROWS", 1, _workbook_bytes(rows=2)),
    ("UPLOAD_MAX_EXPANDED_BYTES", 1, _workbook_bytes()),
    ("UPLOAD_MAX_ARCHIVE_MEMBERS", 1, _workbook_bytes()),
])
def test_xlsx_workbook_limits_reject_before_dataframe_parse(monkeypatch, setting, limit, content):
    monkeypatch.setattr(settings, setting, limit)
    with pytest.raises(UploadServiceError) as exc:
        load_dataframe_from_upload("portfolio.xlsx", content)
    assert exc.value.status_code == 413


def test_legacy_xls_is_not_in_supported_upload_contract():
    with pytest.raises(UploadServiceError) as exc:
        load_dataframe_from_upload("portfolio.xls", b"legacy")
    assert exc.value.status_code == 422


def test_multiple_worksheets_are_rejected_instead_of_ignoring_data():
    with pytest.raises(UploadServiceError) as exc:
        load_dataframe_from_upload("portfolio.xlsx", _workbook_bytes(sheets=2))
    assert exc.value.status_code == 422


def test_csv_empty_header_does_not_hide_row_limit(monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_MAX_ROWS", 1)
    with pytest.raises(UploadServiceError) as exc:
        load_dataframe_from_upload("portfolio.csv", b"\nTCS,1\nINFY,2\n")
    assert exc.value.status_code == 413


def test_utf8_bom_csv_is_accepted():
    dataframe = load_dataframe_from_upload("portfolio.csv", b"\xef\xbb\xbf" + CSV)
    assert list(dataframe.columns) == ["ticker", "name", "quantity", "average_cost"]
    assert len(dataframe) == 1


def test_invalid_utf8_csv_is_rejected_as_unreadable():
    with pytest.raises(UploadServiceError) as exc:
        load_dataframe_from_upload("portfolio.csv", b"ticker,quantity\nTCS,\xff\n")
    assert exc.value.status_code == 422


@pytest.mark.parametrize("content", [
    b"ticker,quantity,average_cost,quantity\nTCS,1,100,2\n",
    b"ticker,quantity,average_cost, quantity \nTCS,1,100,2\n",
    b"ticker,quantity,average_cost\nTCS,1,100,200\n",
    b"ticker,quantity,average_cost\nTCS,1\n",
])
def test_csv_ambiguous_headers_and_extra_cells_are_rejected(content):
    with pytest.raises(UploadServiceError) as exc:
        load_dataframe_from_upload("portfolio.csv", content)
    assert exc.value.status_code == 422


def test_quoted_multiline_csv_with_consistent_cells_is_accepted():
    content = b'ticker,name,quantity,average_cost\nTCS,"Tata,\nConsultancy",1,100\n'
    dataframe = load_dataframe_from_upload("portfolio.csv", content)
    assert len(dataframe) == 1
    assert dataframe.iloc[0]["name"] == "Tata,\nConsultancy"


def test_blank_physical_csv_lines_do_not_change_column_width():
    dataframe = load_dataframe_from_upload(
        "portfolio.csv", b"ticker,quantity,average_cost\nTCS,1,100\n\n",
    )
    assert len(dataframe) == 1


@pytest.mark.parametrize("path", [
    "/api/v1/upload/parse",
    "/api/v1/upload/confirm",
    "/api/v1/upload/v2/confirm",
    "/api/v1/portfolio/upload",
    "/api/v1/portfolios/999999/refresh",
])
def test_duplicate_header_is_rejected_by_every_upload_route(client, path):
    content = b"ticker,quantity,average_cost,quantity\nTCS,1,100,2\n"
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(
        path,
        files={"file": ("portfolio.csv", content, "text/csv")},
        data={"column_mapping": MAPPING},
    )
    assert response.status_code == 422
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before


def test_xlsx_duplicate_header_is_rejected():
    workbook = Workbook()
    workbook.active.append(["ticker", "quantity", "average_cost", "quantity"])
    workbook.active.append(["TCS", 1, 100, 2])
    output = BytesIO()
    workbook.save(output)
    with pytest.raises(UploadServiceError) as exc:
        load_dataframe_from_upload("portfolio.xlsx", output.getvalue())
    assert exc.value.status_code == 422


def test_malformed_xlsx_worksheet_is_rejected_as_file_error():
    output = BytesIO()
    with ZipFile(BytesIO(_workbook_bytes())) as source, ZipFile(output, "w") as target:
        for member in source.infolist():
            payload = source.read(member.filename)
            if member.filename == "xl/worksheets/sheet1.xml":
                payload = b"<worksheet><sheetData><row"
            target.writestr(member, payload)
    with pytest.raises(UploadServiceError) as exc:
        load_dataframe_from_upload("portfolio.xlsx", output.getvalue())
    assert exc.value.status_code == 422


def test_lazily_parsed_xlsx_xml_error_is_sanitized():
    output = BytesIO()
    with ZipFile(BytesIO(_workbook_bytes())) as source, ZipFile(output, "w") as target:
        for member in source.infolist():
            payload = source.read(member.filename)
            if member.filename == "xl/worksheets/sheet1.xml":
                payload = payload.replace(b"<sheetData>", b"<sheetData><broken", 1)
            target.writestr(member, payload)
    with pytest.raises(UploadServiceError) as exc:
        load_dataframe_from_upload("portfolio.xlsx", output.getvalue())
    assert exc.value.status_code == 422


def test_xlsx_exact_row_limit_is_accepted(monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_MAX_ROWS", 1)
    assert len(load_dataframe_from_upload("portfolio.xlsx", _workbook_bytes(rows=1))) == 1


@pytest.mark.parametrize("path", [
    "/api/v1/upload/parse",
    "/api/v1/upload/confirm",
    "/api/v1/upload/v2/confirm",
    "/api/v1/portfolio/upload",
    "/api/v1/portfolios/999999/refresh",
])
def test_xlsx_row_cap_applies_to_every_route_without_persisting(client, monkeypatch, path):
    monkeypatch.setattr(settings, "UPLOAD_MAX_ROWS", 1)
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(
        path,
        files={"file": ("portfolio.xlsx", _workbook_bytes(rows=2), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"column_mapping": MAPPING},
    )
    assert response.status_code == 413
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before


@pytest.mark.asyncio
async def test_bounded_reader_never_requests_the_whole_oversized_file(monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_MAX_FILE_BYTES", 8)

    class ProbeUpload:
        filename = "portfolio.csv"

        def __init__(self):
            self.read_sizes = []

        async def read(self, size):
            self.read_sizes.append(size)
            return b"x" * size

    upload = ProbeUpload()
    with pytest.raises(UploadServiceError) as exc:
        await read_bounded_upload(upload)
    assert exc.value.status_code == 413
    assert upload.read_sizes == [9]


def test_legacy_upload_does_not_write_a_shared_raw_file(client, monkeypatch):
    import pandas as pd

    def reject_shared_csv(*_args, **_kwargs):
        raise AssertionError("Upload must not write a shared CSV")

    monkeypatch.setattr(pd.DataFrame, "to_csv", reject_shared_csv)
    response = client.post(
        "/api/v1/portfolio/upload",
        files={"file": ("portfolio.csv", CSV, "text/csv")},
    )
    assert response.status_code == 200
    assert response.json()["holdings_parsed"] == 1
