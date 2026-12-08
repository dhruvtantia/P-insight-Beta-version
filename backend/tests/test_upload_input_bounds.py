"""Shared byte limits and compatibility upload boundaries."""

import json

import pytest

from app.core.config import settings
from app.db.database import SessionLocal
from app.models.portfolio import Holding, Portfolio
from app.services.upload_file_utils import (
    UploadServiceError, load_dataframe_from_upload, read_bounded_upload,
)


CSV = b"ticker,name,quantity,average_cost\nTCS,Test holding,1,100\n"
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


def test_legacy_upload_does_not_write_a_shared_raw_file(client, monkeypatch, tmp_path):
    import app.api.v1.endpoints.portfolio as portfolio_endpoint

    monkeypatch.setattr(portfolio_endpoint, "UPLOADS_PATH", tmp_path, raising=False)
    response = client.post(
        "/api/v1/portfolio/upload",
        files={"file": ("portfolio.csv", CSV, "text/csv")},
    )
    assert response.status_code == 200
    assert response.json()["holdings_parsed"] == 1
    assert list(tmp_path.iterdir()) == []
