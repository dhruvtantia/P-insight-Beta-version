"""CSV and XLSX holdings must have the same canonical values."""

from io import BytesIO

import pytest
from openpyxl import Workbook

from app.db.database import SessionLocal
from app.ingestion.column_detector import detect_columns
from app.ingestion.normalizer import _clean_numeric, normalize_to_holdings, preview_rows
from app.models.portfolio import Portfolio
from app.services.upload_file_utils import load_dataframe_from_upload, validate_column_mapping
from app.services.upload_v2_service import classify_rows_v2


COLUMNS = ["ticker", "name", "quantity", "average_cost", "current_price", "sector"]
ROWS = [
    ["nse:tcs", "Tata Consultancy Services", 10, 1000.25, 1100, "IT"],
    ["infy", "Infosys", 5, 1500, 1450.5, "IT"],
]


def _csv_bytes() -> bytes:
    return (
        "ticker,name,quantity,average_cost,current_price,sector\n"
        "nse:tcs,Tata Consultancy Services,10,1000.25,1100,IT\n"
        "infy,Infosys,5,1500,1450.5,IT\n"
    ).encode("utf-8")


def _xlsx_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(COLUMNS)
    for row in ROWS:
        sheet.append(row)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _canonical_result(filename: str, content: bytes):
    dataframe = load_dataframe_from_upload(filename, content)
    mapping = detect_columns(list(dataframe.columns)).mapping
    validate_column_mapping(mapping, list(dataframe.columns))
    preview = preview_rows(dataframe, mapping)
    legacy, skipped = normalize_to_holdings(dataframe, mapping)
    v2, rejected, warnings = classify_rows_v2(dataframe, mapping)
    assert not skipped and not rejected and not warnings
    assert [holding.model_dump(mode="json") for holding in legacy] == [
        holding.model_dump(mode="json") for holding in v2
    ]
    return preview, [holding.model_dump(mode="json") for holding in v2]


def test_csv_xlsx_preview_and_confirm_values_match():
    csv_preview, csv_holdings = _canonical_result("portfolio.csv", _csv_bytes())
    xlsx_preview, xlsx_holdings = _canonical_result("portfolio.xlsx", _xlsx_bytes())
    assert csv_preview == xlsx_preview
    assert csv_holdings == xlsx_holdings


@pytest.mark.parametrize("value", ["Infinity", "-Infinity", "1e309"])
def test_nonfinite_numeric_cells_are_not_accepted(value):
    assert _clean_numeric(value) is None
    content = (
        "ticker,name,quantity,average_cost,current_price,sector\n"
        f"TEST,Synthetic,{value},100,110,Technology\n"
    ).encode()
    dataframe = load_dataframe_from_upload("portfolio.csv", content)
    mapping = detect_columns(list(dataframe.columns)).mapping
    preview = preview_rows(dataframe, mapping)
    legacy, skipped = normalize_to_holdings(dataframe, mapping)
    v2, rejected, _ = classify_rows_v2(dataframe, mapping)
    assert preview[0]["_error"]
    assert legacy == v2 == []
    assert len(skipped) == len(rejected) == 1


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), 10 ** 400])
def test_nonfinite_native_numbers_are_not_accepted(value):
    assert _clean_numeric(value) is None


def test_nonfinite_quantity_is_visible_in_preview_and_cannot_be_confirmed(client):
    content = (
        b"ticker,name,quantity,average_cost\n"
        b"TEST,Synthetic,1e309,100\n"
    )
    files = {"file": ("portfolio.csv", content, "text/csv")}
    preview = client.post("/api/v1/upload/parse", files=files)
    assert preview.status_code == 200
    assert "quantity" in preview.json()["preview_rows"][0]["_error"]

    with SessionLocal() as db:
        before = db.query(Portfolio).count()
    confirm = client.post(
        "/api/v1/upload/v2/confirm",
        files=files,
        data={"column_mapping": '{"ticker":"ticker","name":"name","quantity":"quantity","average_cost":"average_cost"}'},
    )
    assert confirm.status_code == 422
    with SessionLocal() as db:
        assert db.query(Portfolio).count() == before


@pytest.mark.parametrize("price", ["not-a-price", "1e309", "-5"])
def test_nonempty_invalid_optional_price_is_rejected_by_both_classifiers(price):
    content = (
        "ticker,name,quantity,average_cost,current_price\n"
        f"TEST,Synthetic,3,100,{price}\n"
    ).encode()
    dataframe = load_dataframe_from_upload("portfolio.csv", content)
    mapping = detect_columns(list(dataframe.columns)).mapping
    preview = preview_rows(dataframe, mapping)
    legacy, skipped = normalize_to_holdings(dataframe, mapping)
    v2, rejected, _ = classify_rows_v2(dataframe, mapping)
    assert "current_price" in preview[0]["_error"]
    assert legacy == v2 == []
    assert len(skipped) == len(rejected) == 1


@pytest.mark.parametrize("price", ["", "-", "N/A"])
def test_explicit_missing_optional_price_remains_allowed(price):
    content = (
        "ticker,name,quantity,average_cost,current_price\n"
        f"TEST,Synthetic,3,100,{price}\n"
    ).encode()
    dataframe = load_dataframe_from_upload("portfolio.csv", content)
    mapping = detect_columns(list(dataframe.columns)).mapping
    preview = preview_rows(dataframe, mapping)
    legacy, skipped = normalize_to_holdings(dataframe, mapping)
    v2, rejected, _ = classify_rows_v2(dataframe, mapping)
    assert "_error" not in preview[0]
    assert not skipped and not rejected
    assert legacy[0].current_price is v2[0].current_price is None


def test_invalid_optional_price_cannot_be_confirmed(client):
    content = (
        b"ticker,name,quantity,average_cost,current_price\n"
        b"TEST,Synthetic,3,100,1e309\n"
    )
    files = {"file": ("portfolio.csv", content, "text/csv")}
    preview = client.post("/api/v1/upload/parse", files=files)
    assert preview.status_code == 200
    assert "current_price" in preview.json()["preview_rows"][0]["_error"]

    with SessionLocal() as db:
        before = db.query(Portfolio).count()
    data = {"column_mapping": '{"ticker":"ticker","name":"name","quantity":"quantity","average_cost":"average_cost","current_price":"current_price"}'}
    for path in ("/api/v1/upload/v2/confirm", "/api/v1/upload/confirm"):
        confirm = client.post(path, files=files, data=data)
        assert confirm.status_code == 422
        if path.endswith("/upload/confirm"):
            assert "invalid values" in confirm.json()["detail"]
    with SessionLocal() as db:
        assert db.query(Portfolio).count() == before


def test_preview_and_confirm_share_row_warning_reasons():
    content = (
        b"ticker,quantity,average_cost\n"
        b"INE009A01021,500001,200001\n"
    )
    dataframe = load_dataframe_from_upload("portfolio.csv", content)
    mapping = detect_columns(list(dataframe.columns)).mapping
    preview = preview_rows(dataframe, mapping)
    accepted, rejected, warnings = classify_rows_v2(dataframe, mapping)
    assert len(accepted) == len(warnings) == 1
    assert not rejected
    assert len(warnings[0].warnings) == 3
    assert preview[0]["_warnings"] == warnings[0].warnings


def test_preview_and_confirm_share_row_error_reasons():
    content = (
        b"ticker,quantity,average_cost,current_price\n"
        b",0,100,-5\n"
    )
    dataframe = load_dataframe_from_upload("portfolio.csv", content)
    mapping = detect_columns(list(dataframe.columns)).mapping
    preview = preview_rows(dataframe, mapping)
    legacy, skipped = normalize_to_holdings(dataframe, mapping)
    accepted, rejected, warnings = classify_rows_v2(dataframe, mapping)
    assert not legacy and not accepted and not warnings
    assert len(skipped) == len(rejected) == 1
    assert preview[0]["_errors"] == rejected[0].reasons
    assert skipped[0]["error"] == "; ".join(rejected[0].reasons)
