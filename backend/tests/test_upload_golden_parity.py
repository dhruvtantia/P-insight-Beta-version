"""CSV and XLSX holdings must have the same canonical values."""

from io import BytesIO

from openpyxl import Workbook

from app.ingestion.column_detector import detect_columns
from app.ingestion.normalizer import normalize_to_holdings, preview_rows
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
