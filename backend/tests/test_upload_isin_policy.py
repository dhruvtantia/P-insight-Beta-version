"""Preview and confirm apply the same ISIN warning policy."""

import json

import pytest

from app.core.config import settings
from app.db.database import SessionLocal
from app.models.portfolio import Holding


CSV = b"ticker,quantity,average_cost\nINE009A01021,2,100\n"
MAPPING = json.dumps({
    "ticker": "ticker", "quantity": "quantity", "average_cost": "average_cost",
})


@pytest.mark.parametrize("confirm_path", [
    "/api/v1/upload/confirm",
    "/api/v1/upload/v2/confirm",
])
def test_isin_is_previewed_and_imported_with_warning(client, monkeypatch, confirm_path):
    import app.api.v1.endpoints.upload as upload_endpoint
    import app.services.upload_confirm_service as legacy_service

    async def no_background(*_args, **_kwargs):
        return None

    monkeypatch.setattr(settings, "LIVE_API_ENABLED", False)
    monkeypatch.setattr(upload_endpoint, "run_background_enrichment", no_background)
    monkeypatch.setattr(legacy_service, "enrich_holdings", lambda holdings: (holdings, [], 0, None))
    monkeypatch.setattr(legacy_service, "_schedule_legacy_background_work", lambda *_args, **_kwargs: None)

    preview = client.post(
        "/api/v1/upload/parse", files={"file": ("portfolio.csv", CSV, "text/csv")},
    )
    assert preview.status_code == 200
    row = preview.json()["preview_rows"][0]
    assert row["ticker"] == "INE009A01021"
    assert "_error" not in row
    assert "ISIN" in row["_warning"]

    confirmed = client.post(
        confirm_path,
        files={"file": ("portfolio.csv", CSV, "text/csv")},
        data={"column_mapping": MAPPING},
    )
    assert confirmed.status_code == 200
    if confirm_path.endswith("v2/confirm"):
        assert confirmed.json()["rows_valid_with_warning"] == 1
        assert "ISIN" in confirmed.json()["warning_rows"][0]["warnings"][0]
    else:
        assert confirmed.json()["rows_accepted"] == 1
        assert "ISIN" in confirmed.json()["message"]

    with SessionLocal() as db:
        assert db.query(Holding).filter_by(ticker="INE009A01021").count() == 1
