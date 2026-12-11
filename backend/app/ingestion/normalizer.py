"""
Portfolio Normalizer
---------------------
Given a file (CSV or Excel) and a column mapping (canonical_field → original_col),
produces a list of HoldingBase objects ready for database persistence.

Handles real-world messiness:
  - Bounded numeric strings with valid grouping and explicit INR price prefixes
  - Ticker case normalisation (upper) and common exchange suffixes (.NS, .BO, .BSE)
  - Empty / NaN cells — treated as None for optional fields or raise for required
  - Duplicate tickers — rejected by the shared upload command boundary
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pandas as pd
from app.core.public_errors import FailureReason
from app.ingestion.currency import currency_errors
from app.ingestion.asset_class import classify_asset_class
from app.ingestion.text import validate_import_text, unsupported_character
from app.ingestion.dates import parse_date as _clean_date
from app.ingestion.numeric import parse_numeric, parse_import_number
from app.ingestion.identifiers import normalize_identifier, valid_indian_isin
from app.ingestion.units import unit_errors

from app.schemas.portfolio import HoldingBase

_WARN_LARGE_QTY = 500_000
_WARN_LARGE_PRICE = 200_000
_clean_numeric = parse_numeric  # Compatibility for pure numeric callers.


@dataclass(frozen=True)
class ClassifiedImportRow:
    canonical: dict
    holding: HoldingBase | None
    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    raw_ticker: str | None

    def preview(self) -> dict:
        row = self.canonical.copy()
        if self.errors:
            row["_errors"] = list(self.errors)
            row["_error"] = "; ".join(self.errors)
        if self.warnings:
            row["_warnings"] = list(self.warnings)
            row["_warning"] = " ".join(self.warnings)
        return row

# ─── Numeric cleaning ─────────────────────────────────────────────────────────


def invalid_optional_price(raw, parsed: float | None) -> bool:
    if parsed is not None:
        return parsed < 0
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return False
    return str(raw).strip().lower() not in ("", "-", "n/a", "na", "none", "nan")


def _format_warning_number(value: float, decimals: int) -> str:
    if value >= 1_000_000_000_000:
        return f"{value:.2e}"
    return f"{value:,.{decimals}f}"


# ─── Ticker normalisation ─────────────────────────────────────────────────────

# Strip common broker-injected exchange prefixes: "NSE:TCS" → "TCS"
def _is_isin(val: str) -> bool:
    return valid_indian_isin(val)


def isin_warning(ticker: str | None) -> str | None:
    if ticker and _is_isin(ticker):
        return (
            f"Ticker '{ticker}' looks like an ISIN. It will be imported, but "
            "price and fundamentals lookup by exchange symbol may not succeed. "
            "Use an NSE/BSE ticker when available."
        )
    return None


def _clean_ticker(val) -> Optional[str]:
    return normalize_identifier(val)[0]


# ─── File parsing ─────────────────────────────────────────────────────────────

def read_file_as_dataframe(filepath) -> pd.DataFrame:
    """Read CSV or Excel into a DataFrame. Raises ValueError for unsupported types."""
    path = Path(getattr(filepath, 'name', filepath))
    if path.suffix.lower() == ".csv":
        df = pd.read_csv(filepath, dtype=str, keep_default_na=False)
    elif path.suffix.lower() in {".xlsx", ".xls"}:
        df = pd.read_excel(filepath, dtype=str, keep_default_na=False,
                           engine='openpyxl' if path.suffix.lower() == '.xlsx' else None)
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
    Invalid rows include the same error reasons used by confirmation.
    """
    rows = []
    for _, raw in df.head(n).iterrows():
        rows.append(classify_import_row(raw, column_mapping).preview())
    return rows


def normalize_to_holdings(
    df: pd.DataFrame,
    column_mapping: dict[str, Optional[str]],
) -> tuple[list[HoldingBase], list[dict]]:
    """
    Convert every row in `df` to a HoldingBase.

    Rows that fail the shared import classifier are skipped. Missing optional
    fields are accepted with None / fallback values.

    Returns:
      holdings:  list of successfully parsed HoldingBase objects
      skipped:   list of dicts with {row_index, raw_ticker, error} for failed rows
    """
    holdings: list[HoldingBase] = []
    skipped: list[dict] = []

    for idx, raw in df.iterrows():
        result = classify_import_row(raw, column_mapping)
        if result.holding is None:
            skipped.append({
                "row_index":  int(idx),       # type: ignore[arg-type]
                "raw_ticker": result.raw_ticker,
                "error":      "; ".join(result.errors),
            })
            continue
        holdings.append(result.holding)

    return holdings, skipped


def missing_optional_columns(column_mapping: dict[str, Optional[str]]) -> list[str]:
    """Return the list of optional canonical fields that were not detected."""
    from app.ingestion.column_detector import OPTIONAL_FIELDS
    return [f for f in OPTIONAL_FIELDS if f != "asset_class" and column_mapping.get(f) is None]


# ─── Shared row classifier ────────────────────────────────────────────────────

def classify_import_row(
    raw: pd.Series, column_mapping: dict[str, Optional[str]],
) -> ClassifiedImportRow:
    """Classify one mapped source row for preview and every confirm path."""
    def get(field: str):
        col = column_mapping.get(field)
        if col is None or col not in raw.index:
            return None
        v = raw[col]
        if isinstance(v, str) and v.strip() == "":
            return None
        return v

    raw_ticker = get("ticker")
    ticker, identifier_errors = normalize_identifier(raw_ticker, raw, column_mapping)
    name_val = get("name")
    name = str(name_val).strip() if name_val is not None else (ticker or "Unknown")

    qty      = parse_import_number(get("quantity"), field="quantity")
    avg_cost = parse_import_number(get("average_cost"), field="average_cost")
    raw_price = get("current_price")
    cur_price = parse_import_number(raw_price, field="current_price")

    sector_val = get("sector")
    sector = str(sector_val).strip() if sector_val is not None else None

    industry_val = get("industry")
    industry = str(industry_val).strip() if industry_val is not None else None

    raw_date = get("purchase_date")
    purchase_date = _clean_date(raw_date)

    notes_val = get("notes")
    notes = str(notes_val).strip() if notes_val is not None else None

    asset_class, asset_errors = classify_asset_class(raw, column_mapping)
    declared_currency_errors = currency_errors(raw, column_mapping)
    errors = list(declared_currency_errors) + list(unit_errors(raw, column_mapping)) + list(asset_errors) + list(identifier_errors)
    if not ticker:
        errors.append("missing ticker")
    if qty is None or qty <= 0:
        errors.append("invalid quantity")
    if avg_cost is None or avg_cost <= 0:
        errors.append("invalid average_cost")
    if invalid_optional_price(raw_price, cur_price):
        errors.append("invalid current_price")

    missing_date = (
        raw_date is None
        or (isinstance(raw_date, float) and pd.isna(raw_date))
        or (isinstance(raw_date, str) and raw_date.strip().lower() in (
            "", "-", "n/a", "na", "none", "nan",
        ))
    )
    if purchase_date is None and not missing_date:
        errors.append("invalid or ambiguous purchase_date; use YYYY-MM-DD")

    canonical: dict = {
        "ticker":        ticker,
        "name":          name,
        "quantity":      qty,
        "average_cost":  avg_cost,
        "current_price": cur_price,
        "sector":        sector,
        "asset_class":   asset_class,
        "currency":      None if declared_currency_errors else "INR",
        "industry":      industry,
        "purchase_date": purchase_date,
        "notes":         notes,
    }
    canonical, text_errors = validate_import_text(canonical)
    errors.extend(text_errors)
    holding = None
    warnings: list[str] = []
    if not errors:
        try:
            holding = HoldingBase(
                **canonical,
                price_status="uploaded_current_price" if cur_price is not None else None,
                price_source="uploaded_csv" if cur_price is not None else None,
                data_source="uploaded",
            )
        except Exception:
            errors.append(FailureReason.INVALID_ROW.value)

    if holding is not None:
        identifier_warning = isin_warning(ticker)
        if identifier_warning:
            warnings.append(identifier_warning)
        if qty > _WARN_LARGE_QTY:
            warnings.append(
                f"Very large quantity {_format_warning_number(qty, 0)} — please verify this is correct."
            )
        if avg_cost > _WARN_LARGE_PRICE:
            warnings.append(
                f"High unit price ₹{_format_warning_number(avg_cost, 2)} — please verify "
                f"(MRF, Shree Cement etc. are valid; most others are not this expensive)."
            )

    raw_ticker_label = str(raw_ticker) if raw_ticker is not None else None
    if raw_ticker_label is not None:
        raw_ticker_label = ''.join('?' if unsupported_character(char) else char for char in raw_ticker_label[:64])
    if raw_ticker is not None and len(str(raw_ticker)) > 64:
        raw_ticker_label = raw_ticker_label[:61] + "..."
    return ClassifiedImportRow(
        canonical=canonical, holding=holding, errors=tuple(errors),
        warnings=tuple(warnings),
        raw_ticker=raw_ticker_label,
    )
