"""W4 import diagnostics must be bounded without hiding total row counts."""

import logging

import pandas as pd

from app.ingestion.normalizer import classify_import_row
from app.schemas.portfolio import HoldingBase
from app.schemas.upload_v2 import RejectedRow, WarningRow
from app.services.upload_v2_service import build_v2_response


def test_v2_detail_lists_are_capped_but_counts_are_exact():
    rejected = [RejectedRow(row_index=index, raw_ticker=f"BAD{index}", reasons=["invalid quantity"])
                for index in range(25)]
    warnings = [WarningRow(row_index=index, ticker=f"TEST{index}", warnings=["Review value"])
                for index in range(25)]
    accepted = [HoldingBase(ticker=f"TEST{index}", name="Synthetic", quantity=1, average_cost=100)
                for index in range(26)]

    result = build_v2_response(
        portfolio_id=1, filename="synthetic.csv", accepted=accepted,
        rejected=rejected, warning_rows=warnings, total_rows=51,
    )
    assert (result.rows_valid, result.rows_valid_with_warning, result.rows_invalid) == (1, 25, 25)
    assert len(result.rejected_rows) == len(result.warning_rows) == 20


def test_row_diagnostics_do_not_echo_long_source_values(caplog):
    caplog.set_level(logging.DEBUG, logger="app.ingestion.normalizer")
    long_value = "private-value-" * 400
    row = pd.Series({
        "ticker": long_value,
        "quantity": long_value,
        "average_cost": "100",
        "current_price": long_value,
    })
    mapping = {field: field for field in row.index}
    result = classify_import_row(row, mapping)
    assert result.holding is None
    assert result.raw_ticker is not None and len(result.raw_ticker) <= 64
    assert result.errors and all(len(reason) <= 128 for reason in result.errors)
    assert long_value not in result.preview()["_error"]
    assert long_value not in caplog.text


def test_warning_for_extreme_finite_quantity_stays_short():
    row = pd.Series({"ticker": "TEST", "quantity": "1e300", "average_cost": "100"})
    result = classify_import_row(row, {field: field for field in row.index})
    assert result.holding is not None
    assert result.warnings and all(len(warning) <= 256 for warning in result.warnings)
