"""The V2 confirm command must match the file the user previewed."""

from hashlib import sha256
import json

import pytest
from fastapi import BackgroundTasks

from app.core.config import settings
from app.db.database import SessionLocal
from app.models.portfolio import Holding, Portfolio
from app.services.upload_file_utils import UploadServiceError
from app.services.upload_v2_service import confirm_upload_v2_file


CSV = b"ticker,quantity,average_cost\nTCS,1,100\n"
CHANGED_CSV = b"ticker,quantity,average_cost\nTCS,2,100\n"
MAPPING = json.dumps({
    "ticker": "ticker", "quantity": "quantity", "average_cost": "average_cost",
})


def test_parse_returns_stable_source_digest(client):
    first = client.post("/api/v1/upload/parse", files={"file": ("portfolio.csv", CSV, "text/csv")})
    second = client.post("/api/v1/upload/parse", files={"file": ("portfolio.csv", CSV, "text/csv")})
    assert first.status_code == second.status_code == 200
    assert first.json()["source_digest"] == second.json()["source_digest"] == sha256(CSV).hexdigest()
    assert len(first.json()["import_command_id"]) == 32
    assert first.json()["import_command_id"] != second.json()["import_command_id"]


@pytest.mark.parametrize("content,digest,status", [
    (CSV, "0" * 64, 409),
    (CHANGED_CSV, sha256(CSV).hexdigest(), 409),
    (CSV, "not-a-sha256", 422),
])
def test_confirm_rejects_nonmatching_preview_before_persisting(client, content, digest, status):
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(
        "/api/v1/upload/v2/confirm",
        files={"file": ("portfolio.csv", content, "text/csv")},
        data={"column_mapping": MAPPING, "source_digest": digest},
    )
    assert response.status_code == status
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before


def test_confirm_accepts_matching_preview_digest(client, monkeypatch):
    import app.api.v1.endpoints.upload as upload_endpoint

    async def no_background(*_args, **_kwargs):
        return None

    monkeypatch.setattr(upload_endpoint, "run_background_enrichment", no_background)
    preview = client.post("/api/v1/upload/parse", files={"file": ("portfolio.csv", CSV, "text/csv")})
    assert preview.status_code == 200
    confirmed = client.post(
        "/api/v1/upload/v2/confirm",
        files={"file": ("portfolio.csv", CSV, "text/csv")},
        data={"column_mapping": MAPPING, "source_digest": preview.json()["source_digest"]},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["rows_valid"] == 1


@pytest.mark.asyncio
async def test_direct_confirm_checks_file_limit_before_digest(monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_MAX_FILE_BYTES", len(CSV) - 1)
    with pytest.raises(UploadServiceError) as exc:
        await confirm_upload_v2_file(
            filename="portfolio.csv", content=CSV, column_mapping=MAPPING,
            source_digest="0" * 64, background_tasks=BackgroundTasks(), user_id=None,
        )
    assert exc.value.status_code == 413
