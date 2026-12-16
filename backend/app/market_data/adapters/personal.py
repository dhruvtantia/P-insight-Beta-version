"""Personal-use Yahoo Finance adapter. Owner's own machine only; see provider_policy.

One batched download per stage process. Raw frames and vendor errors stay in this
module; callers only see closed Observation values labelled "personal_feed".
"""
from datetime import datetime, time, timezone

from app.market_data.adapters import ProviderAdapter
from app.market_data.contracts import Observation, unavailable

MAX_DAYS = 400


def yahoo_symbol(ticker):
    return ticker if ticker.endswith((".NS", ".BO")) else ticker + ".NS"


def fetch_daily_closes(symbols):
    """{symbol: [(date, close), ...]} for about one year; missing symbols are omitted."""
    import yfinance as yf

    frame = yf.download(
        list(symbols), period="1y", interval="1d", auto_adjust=False,
        progress=False, group_by="ticker", threads=False,
    )
    out = {}
    for symbol in symbols:
        try:
            closes = (frame[symbol]["Close"] if len(symbols) > 1 else frame["Close"]).dropna()
            if getattr(closes, "ndim", 1) > 1:  # single-symbol frames may nest the column
                closes = closes.iloc[:, 0]
        except (KeyError, AttributeError):
            continue
        rows = [(idx.date(), float(value)) for idx, value in closes.items()]
        if rows:
            out[symbol] = rows[-MAX_DAYS:]
    return out


class PersonalAdapter(ProviderAdapter):
    def __init__(self, tickers):
        self.symbols = {t: yahoo_symbol(t) for t in tickers}
        self._closes = None

    def _data(self, ticker):
        if self._closes is None:
            self._closes = fetch_daily_closes(sorted(set(self.symbols.values())))
        return self._closes.get(self.symbols.get(ticker) or yahoo_symbol(ticker), [])

    def _point(self, holding, kind, day, close):
        return Observation(
            ticker=holding["ticker"], kind=kind, value=close, metric="close", unit="INR/share",
            currency="INR", as_of=datetime.combine(day, time(10), tzinfo=timezone.utc),
            timestamp_kind="market", source="personal_feed", quality="available", coverage=1,
        )

    def _missing(self, holding, kind):
        return unavailable(
            holding["ticker"], kind, source="personal_feed", quality="provider_failed",
            reason="no_observation",
        )

    def resolve(self, h):
        # Identity is a local normalisation of the ticker, not a vendor claim.
        return Observation(
            ticker=h["ticker"], kind="instrument", metric="identity", unit="identity",
            value={"ticker": h["ticker"], "exchange": "BSE" if h["ticker"].endswith(".BO") else "NSE",
                   "asset_class": h.get("asset_class") or "Equity"},
            currency="INR", as_of=datetime.now(timezone.utc), timestamp_kind="recorded",
            source="personal_feed", quality="available", coverage=1,
        )

    def profile(self, h):
        return unavailable(h["ticker"], "profile", source="personal_feed", reason="provider_disabled")

    def fundamentals(self, h):
        return unavailable(h["ticker"], "fundamentals", source="personal_feed", reason="provider_disabled")

    def peers(self, h):
        return unavailable(h["ticker"], "peers", source="personal_feed", reason="provider_disabled")

    def price(self, h):
        rows = self._data(h["ticker"])
        return self._point(h, "price", *rows[-1]) if rows else self._missing(h, "price")

    def history(self, h):
        rows = self._data(h["ticker"])
        return [self._point(h, "history", d, c) for d, c in rows] if rows else [self._missing(h, "history")]
