"""Duplicate positions must be resolved explicitly before an upload is accepted."""

import json
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.db.database import SessionLocal
from app.models.portfolio import Holding, Portfolio


CSV = b"ticker,quantity,average_cost\nNSE:TCS,1,100\ntcs,2,200\n"
MAPPING = json.dumps({
    "ticker": "ticker", "quantity": "quantity", "average_cost": "average_cost",
})


def _xlsx_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["ticker", "quantity", "average_cost"])
    sheet.append(["NSE:TCS", 1, 100])
    sheet.append(["tcs", 2, 200])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


@pytest.mark.parametrize("filename,content,mime", [
    pytest.param("portfolio.csv", CSV, "text/csv", id="csv"),
    pytest.param(
        "portfolio.xlsx", _xlsx_bytes(),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", id="xlsx",
    ),
])
@pytest.mark.parametrize("path", [
    "/api/v1/upload/parse",
    "/api/v1/upload/confirm",
    "/api/v1/upload/v2/confirm",
    "/api/v1/portfolio/upload",
    "/api/v1/portfolios/999999/refresh",
])
def test_duplicate_tickers_reject_every_upload_path_without_persisting(
    client, path, filename, content, mime,
):
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(
        path,
        files={"file": (filename, content, mime)},
        data={"column_mapping": MAPPING},
    )
    assert response.status_code == 422
    assert "TCS" in response.json()["detail"]
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before


def test_low_confidence_preview_still_rejects_duplicates(client):
    content = b"ticker reference,quantity,average_cost\nNSE:TCS,1,100\ntcs,2,200\n"
    response = client.post(
        "/api/v1/upload/parse",
        files={"file": ("portfolio.csv", content, "text/csv")},
    )
    assert response.status_code == 422
    assert "TCS" in response.json()["detail"]


def test_invalid_duplicate_row_does_not_block_one_valid_position(client, monkeypatch):
    import app.api.v1.endpoints.upload as upload_endpoint

    async def no_background(*_args, **_kwargs):
        return None

    monkeypatch.setattr(upload_endpoint, "run_background_enrichment", no_background)
    content = b"ticker,quantity,average_cost\nTCS,1,100\nNSE:TCS,0,200\n"
    preview = client.post(
        "/api/v1/upload/parse", files={"file": ("portfolio.csv", content, "text/csv")},
    )
    assert preview.status_code == 200
    confirmed = client.post(
        "/api/v1/upload/v2/confirm",
        files={"file": ("portfolio.csv", content, "text/csv")},
        data={"column_mapping": MAPPING, "source_digest": preview.json()["source_digest"]},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["rows_invalid"] == 1
    assert confirmed.json()["rows_valid"] == 1
