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


def test_selected_mapping_changes_the_reviewed_preview(client):
    content = b"symbol,units,first_price,second_price\nTEST,2,100,200\n"
    first = {
        "ticker": "symbol", "quantity": "units",
        "average_cost": "first_price", "current_price": "second_price",
    }
    second = {**first, "average_cost": "second_price", "current_price": "first_price"}
    previews = []
    for mapping in (first, second):
        response = client.post(
            "/api/v1/upload/parse",
            files={"file": ("portfolio.csv", content, "text/csv")},
            data={"column_mapping": json.dumps(mapping)},
        )
        assert response.status_code == 200
        assert response.json()["detected_mapping"] == mapping
        previews.append(response.json())
    assert previews[0]["preview_rows"][0]["average_cost"] == 100
    assert previews[1]["preview_rows"][0]["average_cost"] == 200
    assert previews[0]["source_digest"] == previews[1]["source_digest"]
    assert previews[0]["import_command_id"] != previews[1]["import_command_id"]


def test_selected_preview_mapping_is_validated(client):
    response = client.post(
        "/api/v1/upload/parse",
        files={"file": ("portfolio.csv", CSV, "text/csv")},
        data={"column_mapping": json.dumps({**BASE_MAPPING, "quantity": "missing"})},
    )
    assert response.status_code == 422


def test_preview_counts_match_confirmed_partial_import(client, monkeypatch):
    import app.api.v1.endpoints.upload as upload_endpoint

    async def no_background(*_args, **_kwargs):
        return None

    monkeypatch.setattr(upload_endpoint, "run_background_enrichment", no_background)
    content = b"ticker,quantity,average_cost\nGOOD,2,100\nBAD,0,100\n"
    file = {"file": ("portfolio.csv", content, "text/csv")}
    preview = client.post("/api/v1/upload/parse", files=file)
    assert preview.status_code == 200
    summary = preview.json()
    assert (summary["rows_valid"], summary["rows_valid_with_warning"], summary["rows_invalid"]) == (1, 0, 1)
    confirmed = client.post(
        "/api/v1/upload/v2/confirm", files=file,
        data={
            "column_mapping": json.dumps(summary["detected_mapping"]),
            "source_digest": summary["source_digest"],
            "import_command_id": summary["import_command_id"],
        },
    )
    assert confirmed.status_code == 200
    assert (confirmed.json()["rows_valid"], confirmed.json()["rows_valid_with_warning"], confirmed.json()["rows_invalid"]) == (1, 0, 1)


def test_preview_reports_bounded_errors_beyond_visible_sample(client):
    content = (
        b"ticker,quantity,average_cost\n"
        + b"".join(f"GOOD{i},2,100\n".encode() for i in range(7))
        + b"".join(f"BAD{i},0,100\n".encode() for i in range(22))
    )
    response = client.post(
        "/api/v1/upload/parse",
        files={"file": ("portfolio.csv", content, "text/csv")},
    )
    assert response.status_code == 200
    preview = response.json()
    assert len(preview["preview_rows"]) == 6
    assert (preview["rows_valid"], preview["rows_invalid"]) == (7, 22)
    assert len(preview["rejected_rows"]) == 20
    assert preview["rejected_rows"][0]["row_index"] == 7
    assert preview["rejected_rows"][0]["reasons"] == ["invalid quantity"]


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
