"""Adapter selection is closed; no customer-facing external feed is enabled."""
from abc import ABC, abstractmethod
from datetime import datetime, timezone
import os

from app.market_data.contracts import Observation, unavailable

FIXTURE_AS_OF = datetime(2024, 4, 16, 12, tzinfo=timezone.utc)


class ProviderAdapter(ABC):
    """Raw symbols, vendor objects and credentials remain behind this interface."""

    @abstractmethod
    def resolve(self, holding: dict) -> Observation:
        ...

    @abstractmethod
    def profile(self, holding: dict) -> Observation:
        ...

    @abstractmethod
    def price(self, holding: dict) -> Observation:
        ...

    @abstractmethod
    def fundamentals(self, holding: dict) -> Observation:
        ...

    @abstractmethod
    def peers(self, holding: dict) -> Observation:
        ...

    @abstractmethod
    def history(self, holding: dict) -> list[Observation]:
        ...


class OfflineAdapter(ProviderAdapter):
    def resolve(self, holding):
        return unavailable(
            holding["ticker"], "instrument", quality="missing", reason="provider_disabled"
        )

    def profile(self, holding):
        return unavailable(holding["ticker"], "profile")

    def price(self, holding):
        return unavailable(holding["ticker"], "price")

    def fundamentals(self, holding):
        return unavailable(
            holding["ticker"],
            "fundamentals",
            quality="unsupported" if holding.get("asset_class") == "ETF" else "missing",
            reason="not_applicable" if holding.get("asset_class") == "ETF" else "provider_disabled",
        )

    def peers(self, holding):
        return unavailable(holding["ticker"], "peers")

    def history(self, holding):
        return [unavailable(holding["ticker"], "history")]


class LocalFixtureAdapter(ProviderAdapter):
    """Fixed synthetic observations; never infer live eligibility from a ticker."""

    def __init__(self, tickers):
        from app.core.config import settings

        if settings.APP_ENV != "test" or os.environ.get("PINSIGHT_SYNTHETIC_ONLY") != "true":
            raise ValueError("Fixture observations require the opted-in synthetic profile")
        self.indices = {ticker: index for index, ticker in enumerate(tickers)}

    def _value(self, holding, kind, value, metric, unit):
        return Observation(
            ticker=holding["ticker"],
            kind=kind,
            value=value,
            metric=metric,
            unit=unit,
            currency="INR",
            as_of=FIXTURE_AS_OF,
            source="local_fixture",
            quality="synthetic",
            coverage=1,
        )

    def resolve(self, h):
        if (
            h.get("currency", "INR") != "INR"
            or h.get("asset_class", "Equity") not in ("Equity", "ETF")
            or h["ticker"].startswith("INE")
            or h["ticker"] == "FIXTUREUNSUP"
        ):
            return unavailable(
                h["ticker"],
                "instrument",
                quality="unsupported",
                source="local_fixture",
                reason="unresolved_instrument",
            )
        return self._value(
            h,
            "instrument",
            {
                "ticker": h["ticker"],
                "exchange": "BSE" if h["ticker"].endswith(".BO") else "NSE",
                "asset_class": h.get("asset_class") or "Equity",
            },
            "identity",
            "identity",
        )

    def profile(self, h):
        return self._value(
            h,
            "profile",
            {"name": "Synthetic holding", "sector": "Synthetic", "industry": "Synthetic industry"},
            "classification",
            "classification",
        )

    def price(self, h):
        if h["ticker"] == "FIXTUREMISS":
            return unavailable(
                h["ticker"], "price", source="local_fixture", reason="no_observation"
            )
        if h["ticker"] == "FIXTUREFAIL":
            return unavailable(
                h["ticker"],
                "price",
                source="local_fixture",
                quality="provider_failed",
                reason="provider_failed",
            )
        if h["ticker"] == "FIXTUREUSD":
            raise ValueError("Unsupported raw quote currency")
        point = self._value(h, "price", 111.0 + self.indices[h["ticker"]], "close", "INR/share")
        return (
            point.model_copy(update={"quality": "stale"})
            if h["ticker"] == "FIXTURESTALE"
            else point
        )

    def fundamentals(self, h):
        if h.get("asset_class") == "ETF":
            return unavailable(
                h["ticker"],
                "fundamentals",
                quality="unsupported",
                source="local_fixture",
                reason="not_applicable",
            )
        return self._value(h, "fundamentals", 20.0, "pe_ratio", "multiple")

    def peers(self, h):
        return self._value(h, "peers", [], "symbols", "ticker_list")

    def history(self, h):
        from datetime import timedelta

        point = self.price(h)
        return [
            point.model_copy(
                update={"kind": "history", "as_of": FIXTURE_AS_OF - timedelta(days=1)}
            ),
            point.model_copy(update={"kind": "history"}),
        ]


def adapter_for(mode, holdings):
    if mode == "offline":
        return OfflineAdapter()
    if mode == "synthetic":
        return LocalFixtureAdapter([h["ticker"] for h in holdings])
    if mode == "personal":
        from app.core.provider_policy import external_provider_allowed

        if not external_provider_allowed():
            raise ValueError("Personal feed is not enabled on this machine")
        from app.market_data.adapters.personal import PersonalAdapter

        return PersonalAdapter([h["ticker"] for h in holdings])
    raise ValueError("No approved customer-facing external provider")
