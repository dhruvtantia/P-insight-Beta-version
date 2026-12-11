"""
Portfolio Management Schemas
------------------------------
Pydantic schemas for the portfolio CRUD endpoints.
Kept separate from schemas/portfolio.py which handles analytics responses.
"""

from __future__ import annotations

import json
import math
from pydantic import BaseModel, Field, computed_field, field_validator
from app.ingestion.metadata import portfolio_display_name
from typing import Optional, Any, Literal
from datetime import datetime

# Sources that can be refreshed by the user (re-upload or broker sync)
_REFRESHABLE_SOURCES = {"uploaded", "broker"}


def _finite_metadata_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('Invalid source metadata number')
    return number


def _invalid_metadata_constant(value):
    raise ValueError('Invalid source metadata constant')


class PortfolioMeta(BaseModel):
    """Lightweight portfolio summary — no holdings included."""
    id:              int
    name:            str
    source:          str           # "mock" | "uploaded" | "manual" | "broker"
    data_classification: Literal["synthetic", "user_supplied", "broker_reported", "unknown"]
    is_active:       bool
    active_revision_id: Optional[int] = None
    description:     Optional[str]      = None
    upload_filename: Optional[str]      = None
    num_holdings:    int                = 0
    last_synced_at:  Optional[datetime] = None
    source_metadata: Optional[str]      = None   # JSON string; parsed by frontend

    created_at:      datetime
    updated_at:      datetime

    model_config = {"from_attributes": True}

    @computed_field  # type: ignore[misc]
    @property
    def is_refreshable(self) -> bool:
        """True for sources where the user can re-import/sync data."""
        return self.source in _REFRESHABLE_SOURCES

    @computed_field  # type: ignore[misc]
    @property
    def source_meta_parsed(self) -> dict[str, Any]:
        """Convenience: source_metadata as a parsed dict (empty if null/invalid)."""
        if not self.source_metadata:
            return {}
        try:
            value = json.loads(self.source_metadata, parse_float=_finite_metadata_number,
                               parse_constant=_invalid_metadata_constant)
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}


class PortfolioListResponse(BaseModel):
    portfolios:    list[PortfolioMeta]
    active_id:     Optional[int] = None


class PortfolioRenameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)

    @field_validator('name', mode='before')
    @classmethod
    def valid_name(cls, value):
        return portfolio_display_name(value)


class PortfolioCreateRequest(BaseModel):
    name:        str = Field(..., min_length=1, max_length=100)
    source:      Literal["manual"] = "manual"
    description: Optional[str] = None

    @field_validator('name', mode='before')
    @classmethod
    def valid_name(cls, value):
        return portfolio_display_name(value)


class ActivateResponse(BaseModel):
    success:          bool
    activated_id:     int
    activated_name:   str
    previously_active: Optional[int] = None


class DeleteResponse(BaseModel):
    success:  bool
    deleted_id: int
    message:  str


class RefreshResponse(BaseModel):
    """Returned by POST /portfolios/{id}/refresh — re-import into an existing portfolio."""
    success:             bool
    portfolio_id:        int
    filename:            str
    holdings_parsed:     int
    revision_id:         Optional[int] = None
    job_id:              Optional[int] = None
    rows_skipped:        int
    pre_refresh_snapshot_id:  Optional[int] = None
    post_refresh_snapshot_id: Optional[int] = None
    message:             str
