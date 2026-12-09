"""
Portfolio Normalizer
---------------------
Given a file (CSV or Excel) and a column mapping (canonical_field → original_col),
produces a list of HoldingBase objects ready for database persistence.

Handles real-world messiness:
  - Numeric strings with commas, ₹/Rs./$ prefix, trailing units
  - Ticker case normalisation (upper) and common exchange suffixes (.NS, .BO, .BSE)
  - Empty / NaN cells — treated as None for optional fields or raise for required
  - Duplicate tickers — kept as-is (user decides in preview)
"""

from __future__ import annotations

import re
import logging
import math
from pathlib import Path
from typing import Optional

import pandas as pd
from app.core.public_errors import FailureReason

from app.schemas.portfolio import HoldingBase

logger = logging.getLogger(__name__)

# ─── Numeric cleaning ─────────────────────────────────────────────────────────

_CURRENCY_RE = re.compile(r"^[\u20b9₹RsSs$£€\s]+")      # strip leading ₹, Rs, $
_UNIT_RE      = re.compile(r"[A-Za-z\s]+$")               # strip trailing units/text


def _clean_numeric(val) -> Optional[float]:
    """Parse a potentially messy numeric cell: '₹1,23,456.78' → 123456.78."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, (int, float)):
        try:
            number = float(val)
        except OverflowError:
            return None
        return number if math.isfinite(number) else None
    text = str(val).strip()
    if not text or text.lower() in ("nan", "none", "-", "n/a", "na"):
        return None
    text = _CURRENCY_RE.sub("", text)   # drop currency prefix
    text = _UNIT_RE.sub("", text)        # drop trailing units
    text = text.replace(",", "").strip() # remove thousands separators
    try:
        number = float(text)
    except ValueError:
        logger.warning("Could not parse numeric value: %r", val)
        return None
    return number if math.isfinite(number) else None


def invalid_optional_price(raw, parsed: float | None) -> bool:
    if parsed is not None:
        return parsed < 0
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return False
    return str(raw).strip().lower() not in ("", "-", "n/a", "na", "none", "nan")


# ─── Ticker normalisation ─────────────────────────────────────────────────────

# Strip common broker-injected exchange prefixes: "NSE:TCS" → "TCS"
_EXCHANGE_PREFIX_RE = re.compile(
    r"^(?:NSE|BSE|NSE/BSE|BSE/NSE)[:/]",
    re.IGNORECASE,
)

# ISIN pattern: 2 uppercase letters + 10 alphanumeric chars (total 12)
# e.g. INE009A01021 (Infosys), INE002A01018 (Reliance)
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{10}$")


def _is_isin(val: str) -> bool:
    """Return True if val looks like an ISIN (not a ticker symbol)."""
    return bool(_ISIN_RE.match(val)) and val[:2] in (
        "IN", "US", "GB", "AU", "HK", "SG", "JP", "DE", "FR", "CA"
    )


def isin_warning(ticker: str | None) -> str | None:
    if ticker and _is_isin(ticker):
        return (
            f"Ticker '{ticker}' looks like an ISIN. It will be imported, but "
            "price and fundamentals lookup by exchange symbol may not succeed. "
            "Use an NSE/BSE ticker when available."
        )
    return None


def _clean_ticker(val) -> Optional[str]:
    """
    Upper-case, strip, and normalise a raw ticker cell.

    Handles:
      - Exchange prefixes:  "NSE:TCS" → "TCS",  "BSE/INFY" → "INFY"
      - Bloomberg suffix:   "TCS IN" is left as-is (enrichment handles variants)
      - Whitespace and case: always stripped and upper-cased

    Does NOT add exchange suffixes (.NS / .BO) — that is the enrichment layer's job.
    """
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    text = str(val).strip().upper()
    if not text or text in ("NAN", "NONE", "N/A", "NA", "-"):
        return None
    # Strip exchange prefix (NSE:, BSE:, NSE/, BSE/)
    text = _EXCHANGE_PREFIX_RE.sub("", text).strip()
    return text or None


# ─── Purchase date normalisation ──────────────────────────────────────────────

_DATE_FORMATS = [
    "%Y-%m-%d",    # 2023-04-15  (ISO)
    "%d-%m-%Y",    # 15-04-2023  (Indian)
    "%d/%m/%Y",    # 15/04/2023
    "%m/%d/%Y",    # 04/15/2023  (US)
    "%d %b %Y",    # 15 Apr 2023
    "%d-%b-%Y",    # 15-Apr-2023
    "%B %d, %Y",   # April 15, 2023
    "%d %B %Y",    # 15 April 2023
    "%Y%m%d",      # 20230415
]


def _clean_date(val) -> Optional[str]:
    """
    Parse a date cell and normalise to YYYY-MM-DD.
    Returns None if the value is empty or unparseable — never raises.
    """
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    # pandas Timestamp / datetime object — use strftime directly
    if hasattr(val, "strftime"):
        try:
            return val.strftime("%Y-%m-%d")
        except Exception:
            pass
    text = str(val).strip()
    if not text or text.lower() in ("nan", "none", "-", "n/a", "na"):
        return None
    # Try known date formats
    from datetime import datetime as _dt
    for fmt in _DATE_FORMATS:
        try:
            return _dt.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    # Return the raw string if nothing matched — preserve what the user had
    logger.debug("Could not parse date %r — storing as-is", text)
    return text


# ─── File parsing ─────────────────────────────────────────────────────────────

def read_file_as_dataframe(filepath: str | Path) -> pd.DataFrame:
    """Read CSV or Excel into a DataFrame. Raises ValueError for unsupported types."""
    path = Path(filepath)
    if path.suffix.lower() == ".csv":
        df = pd.read_csv(filepath, dtype=str, keep_default_na=False)
    elif path.suffix.lower() in {".xlsx", ".xls"}:
        df = pd.read_excel(filepath, dtype=str, keep_default_na=False)
    else:
        raise ValueError(f"Unsupported file type: {path.suffix}")
    # Trim surrounding whitespace from all column names and string values
    df.columns = df.columns.str.strip()
    return df


def preview_rows(
    df: pd.DataFrame,
    column_mapping: dict[str, Optional[str]],
    n: int = 6,
) -> list[dict]:
    """
    Return the first `n` rows in canonical form for preview.
    Missing optional columns will have None values.
    Invalid rows (missing required fields) are included with 'parse_error' set.
    """
    rows = []
    for _, raw in df.head(n).iterrows():
        row = _map_row(raw, column_mapping)
        rows.append(row)
    return rows


def normalize_to_holdings(
    df: pd.DataFrame,
    column_mapping: dict[str, Optional[str]],
) -> tuple[list[HoldingBase], list[dict]]:
    """
    Convert every row in `df` to a HoldingBase.

    Only rows that fail REQUIRED field validation (ticker, quantity, average_cost)
    are skipped. Missing optional fields (name, current_price, sector) are
    accepted with None / fallback values — post-import enrichment fills them in.

    Returns:
      holdings:  list of successfully parsed HoldingBase objects
      skipped:   list of dicts with {row_index, raw_ticker, error} for failed rows
    """
    holdings: list[HoldingBase] = []
    skipped: list[dict] = []

    for idx, raw in df.iterrows():
        row = _map_row(raw, column_mapping)

        if row.get("_error"):
            skipped.append({
                "row_index":  int(idx),       # type: ignore[arg-type]
                "raw_ticker": row.get("ticker"),
                "error":      row["_error"],
            })
            continue

        try:
            h = HoldingBase(
                ticker=row["ticker"],
                name=row["name"],              # normaliser guarantees non-None fallback
                quantity=row["quantity"],
                average_cost=row["average_cost"],
                current_price=row.get("current_price"),
                price_status="uploaded_current_price" if row.get("current_price") is not None else None,
                price_source="uploaded_csv" if row.get("current_price") is not None else None,
                sector=row.get("sector"),      # None → enrichment fills it later
                industry=row.get("industry"),  # None → enrichment fills it later
                purchase_date=row.get("purchase_date"),
                notes=row.get("notes"),
                asset_class="Equity",
                currency="INR",
                data_source="uploaded",
            )
            holdings.append(h)
        except Exception:
            skipped.append({
                "row_index":  int(idx),       # type: ignore[arg-type]
                "raw_ticker": row.get("ticker"),
                "error":      FailureReason.INVALID_ROW.value,
            })

    return holdings, skipped


def missing_optional_columns(column_mapping: dict[str, Optional[str]]) -> list[str]:
    """Return the list of optional canonical fields that were not detected."""
    from app.ingestion.column_detector import OPTIONAL_FIELDS
    return [f for f in OPTIONAL_FIELDS if column_mapping.get(f) is None]


# ─── Internal row mapper ──────────────────────────────────────────────────────

def _map_row(raw: pd.Series, column_mapping: dict[str, Optional[str]]) -> dict:
    """Map a raw DataFrame row to canonical dict using the column mapping."""
    def get(field: str):
        col = column_mapping.get(field)
        if col is None or col not in raw.index:
            return None
        v = raw[col]
        if isinstance(v, str) and v.strip() == "":
            return None
        return v

    ticker = _clean_ticker(get("ticker"))
    name_val = get("name")
    name = str(name_val).strip() if name_val is not None else (ticker or "Unknown")

    qty      = _clean_numeric(get("quantity"))
    avg_cost = _clean_numeric(get("average_cost"))
    raw_price = get("current_price")
    cur_price = _clean_numeric(raw_price)

    sector_val = get("sector")
    sector = str(sector_val).strip() if sector_val is not None else None

    industry_val = get("industry")
    industry = str(industry_val).strip() if industry_val is not None else None

    purchase_date = _clean_date(get("purchase_date"))

    notes_val = get("notes")
    notes = str(notes_val).strip() if notes_val is not None else None

    errors = []
    if not ticker:
        errors.append("missing ticker")
    if qty is None or qty <= 0:
        errors.append(f"invalid quantity ({get('quantity')!r})")
    if avg_cost is None or avg_cost <= 0:
        errors.append(f"invalid average_cost ({get('average_cost')!r})")
    if invalid_optional_price(raw_price, cur_price):
        errors.append(f"invalid current_price ({raw_price!r})")

    row: dict = {
        "ticker":        ticker,
        "name":          name,
        "quantity":      qty,
        "average_cost":  avg_cost,
        "current_price": cur_price,
        "sector":        sector,
        "industry":      industry,
        "purchase_date": purchase_date,
        "notes":         notes,
    }
    if errors:
        row["_error"] = "; ".join(errors)
    warning = isin_warning(ticker)
    if warning:
        row["_warning"] = warning
    return row
