"""Closed financial units and quality states; no raw provider payloads."""
from datetime import datetime, timezone
from typing import Literal
import math
import re

from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator

Kind = Literal["instrument", "profile", "price", "fundamentals", "peers", "history"]
Quality = Literal[
    "available",
    "synthetic",
    "missing",
    "stale",
    "provider_failed",
    "unsupported",
    "uploaded_current_price",
    "unknown",
]
Source = Literal["uploaded", "local_fixture", "offline", "legacy_unverified", "personal_feed"]
UNITS = {
    "instrument": "identity",
    "profile": "classification",
    "price": "INR/share",
    "fundamentals": "multiple",
    "peers": "ticker_list",
    "history": "INR/share",
}
VALUED = {"available", "synthetic", "uploaded_current_price", "stale"}
_SYMBOL = r"[A-Z0-9][A-Z0-9&_.:-]{0,19}"


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    ticker: str = Field(min_length=1, max_length=20, pattern=rf"^{_SYMBOL}$")
    kind: Kind
    value: float | str | dict | list | None = None
    currency: Literal["INR"] | None
    unit: str = Field(max_length=32)
    as_of: datetime | None
    timestamp_kind: Literal["market", "recorded", "unknown"] = "market"
    source: Source
    quality: Quality
    coverage: float = Field(ge=0, le=1, allow_inf_nan=False)
    metric: Literal["identity", "classification", "close", "pe_ratio", "symbols"]
    reason: Literal[
        "provider_disabled",
        "timeout",
        "rate_limited",
        "provider_failed",
        "invalid_response",
        "unresolved_instrument",
        "unsupported_currency",
        "not_applicable",
        "missing_provenance",
        "no_observation",
    ] | None = None

    @field_validator("value", "coverage", mode="before")
    @classmethod
    def no_booleans(cls, value):
        if isinstance(value, bool):
            raise ValueError("Boolean is not a financial number")
        return value

    @model_validator(mode="after")
    def financial_contract(self):
        if self.unit != UNITS[self.kind]:
            raise ValueError("Observation unit does not match capability")
        expected = {
            "instrument": "identity",
            "profile": "classification",
            "price": "close",
            "history": "close",
            "fundamentals": "pe_ratio",
            "peers": "symbols",
        }[self.kind]
        if self.metric != expected:
            raise ValueError("Observation metric does not match capability")
        if self.as_of is not None:
            if self.as_of.tzinfo is None or self.as_of.utcoffset() is None:
                raise ValueError("Observation timestamps must be timezone-aware")
            object.__setattr__(self, "as_of", self.as_of.astimezone(timezone.utc))
        has_value = self.value is not None
        if (self.quality in VALUED) != has_value:
            raise ValueError("Quality and value disagree")
        if has_value:
            if self.as_of is None or self.currency != "INR" or self.coverage != 1:
                raise ValueError(
                    "Valued observations need currency, timestamp and full instrument coverage"
                )
            if self.kind in ("price", "history", "fundamentals"):
                if (
                    isinstance(self.value, bool)
                    or not isinstance(self.value, (float, int))
                    or not math.isfinite(self.value)
                ):
                    raise ValueError("Financial values must be finite numbers")
                if not 0 < self.value <= (1e9 if self.kind in ("price", "history") else 1e6):
                    raise ValueError("Financial value outside supported range")
            elif self.kind in ("instrument", "profile"):
                keys = (
                    {"ticker", "exchange", "asset_class"}
                    if self.kind == "instrument"
                    else {"name", "sector", "industry"}
                )
                if not isinstance(self.value, dict) or set(self.value) != keys:
                    raise ValueError("Invalid normalized classification")
                if not all(
                    isinstance(v, str) and 0 < len(v) <= 150 and "\x00" not in v
                    for v in self.value.values()
                ):
                    raise ValueError("Invalid normalized classification")
                if self.kind == "instrument" and (
                    self.value["ticker"] != self.ticker
                    or self.value["exchange"] not in ("NSE", "BSE")
                    or self.value["asset_class"] not in ("Equity", "ETF")
                ):
                    raise ValueError("Unsupported instrument identity")
            elif self.kind == "peers":
                if (
                    not isinstance(self.value, list)
                    or len(self.value) > 20
                    or any(not isinstance(v, str) for v in self.value)
                    or len(set(self.value)) != len(self.value)
                ):
                    raise ValueError("Invalid normalized peers")
                if not all(
                    isinstance(v, str) and re.fullmatch(_SYMBOL, v)
                    for v in self.value
                ):
                    raise ValueError("Invalid normalized peers")
        elif self.coverage != 0:
            raise ValueError("Unavailable observations have zero coverage")
        if has_value and self.timestamp_kind == "unknown":
            raise ValueError("Valued observations need a known timestamp meaning")
        if (
            self.source == "uploaded"
            and has_value
            and (
                self.kind != "price"
                or self.quality not in ("uploaded_current_price", "stale")
                or self.timestamp_kind != "recorded"
            )
        ):
            raise ValueError("File prices cannot claim verified market data")
        if self.source == "local_fixture" and self.quality not in (
            "synthetic",
            "missing",
            "stale",
            "provider_failed",
            "unsupported",
        ):
            raise ValueError("Fixtures must be labelled synthetic")
        if self.quality == "synthetic" and self.source != "local_fixture":
            raise ValueError("Synthetic values require the fixture source")
        if self.quality == "uploaded_current_price" and (
            self.source != "uploaded" or self.kind != "price" or self.timestamp_kind != "recorded"
        ):
            raise ValueError("Uploaded prices are reported, not live quotes")
        if self.source == "personal_feed" and has_value and (
            self.kind not in ("price", "history", "instrument")
            or self.quality != "available"
            or (self.kind != "instrument" and self.timestamp_kind != "market")
        ):
            raise ValueError("Personal-feed values are unverified market closes only")
        if self.source in ("offline", "legacy_unverified") and has_value:
            raise ValueError("Unverified sources cannot assert financial observations")
        return self


def unavailable(
    ticker, kind, *, quality="missing", source="offline", reason="provider_disabled", as_of=None
):
    metric = {
        "instrument": "identity",
        "profile": "classification",
        "price": "close",
        "history": "close",
        "fundamentals": "pe_ratio",
        "peers": "symbols",
    }[kind]
    return Observation(
        ticker=ticker,
        kind=kind,
        value=None,
        currency=None,
        unit=UNITS[kind],
        as_of=as_of,
        timestamp_kind="unknown" if as_of is None else "recorded",
        source=source,
        quality=quality,
        coverage=0,
        metric=metric,
        reason=reason,
    )
