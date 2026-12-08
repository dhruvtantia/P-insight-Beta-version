"""Confirm and refresh reject mappings that do not describe the uploaded table."""

import json
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.db.database import SessionLocal
from app.models.portfolio import Holding, Portfolio


CSV = b"ticker,quantity,average_cost\nTCS,1,100\n"
BASE_MAPPING = {
    "ticker": "ticker",
    "quantity": "quantity",
    "average_cost": "average_cost",
}


def _xlsx_bytes():
    workbook = Workbook()
    workbook.active.append(["ticker", "quantity", "average_cost"])
    workbook.active.append(["TCS", 1, 100])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


@pytest.mark.parametrize("filename,content,mime", [
    ("portfolio.csv", CSV, "text/csv"),
    ("portfolio.xlsx", _xlsx_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
])
def test_preview_mapping_round_trips_to_v2_confirm(client, monkeypatch, filename, content, mime):
    import app.api.v1.endpoints.upload as upload_endpoint

    async def no_background(*_args, **_kwargs):
        return None

    monkeypatch.setattr(upload_endpoint, "run_background_enrichment", no_background)
    preview = client.post("/api/v1/upload/parse", files={"file": (filename, content, mime)})
    assert preview.status_code == 200
    mapping = preview.json()["detected_mapping"]
    assert all(mapping[field] for field in BASE_MAPPING)

    confirmed = client.post(
        "/api/v1/upload/v2/confirm",
        files={"file": (filename, content, mime)},
        data={"column_mapping": json.dumps(mapping)},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["rows_valid"] == 1
    assert confirmed.json()["rows_invalid"] == 0


@pytest.mark.parametrize("path", [
    "/api/v1/upload/confirm",
    "/api/v1/upload/v2/confirm",
    "/api/v1/portfolios/999999/refresh",
])
@pytest.mark.parametrize("mapping", [
    {**BASE_MAPPING, "quantity": "missing_column"},
    {**BASE_MAPPING, "quantity": "ticker"},
    {**BASE_MAPPING, "invented_field": "ticker"},
    {"ticker": "ticker", "quantity": "quantity"},
])
def test_invalid_mapping_is_rejected_before_portfolio_mutation(client, path, mapping):
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(
        path,
        files={"file": ("portfolio.csv", CSV, "text/csv")},
        data={"column_mapping": json.dumps(mapping)},
    )
    assert response.status_code == 422
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before
