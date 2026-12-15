import json
from decimal import Decimal

import pytest

from broker_preview.holdings import reconcile
from broker_preview.samples import holdings


def test_exact_totals_pledged_and_pending_only_once():
    result = reconcile(holdings("balanced"))
    a, b = result["rows"]
    assert result["count"] == result["included"] == result["priced"] == result["costed"] == 2
    assert result["flagged"] == 0
    assert (result["invested"], result["value"], result["gain"]) == ("600.00", "615.00", "15.00")
    assert (a["weight"], b["weight"]) == ("39.02", "60.98")
    assert (b["quantity"], b["pledged"], b["sold"], b["gain"]) == (5, 2, 0, "-25.00")
    assert (b["settled"], b["pending"], b["delivered"]) == (4, 1, 4)
    assert b["exchange"] == "BSE"


def test_sale_not_subtracted_twice():
    a = holdings("balanced")[0]
    result = reconcile([dict(a, quantity=60, used_quantity=40, realised_quantity=100, pnl=1200)])
    assert result["rows"][0]["quantity"] == 60 and result["value"] == "7200.00"
    assert result["gain"] == "1200.00"


def test_price_precision_and_pnl_rounding():
    b = holdings("balanced")[1]
    result = reconcile(
        [
            dict(
                b,
                quantity=16,
                t1_quantity=0,
                realised_quantity=16,
                average_price=Decimal("801.78125"),
                last_price=Decimal("762.45"),
                pnl=Decimal("-629.2999999999993"),
            )
        ]
    )
    assert result["invested"] == "12828.50"
    assert result["gain"] == "-629.30"
    assert result["rows"][0]["cost"] == "801.78125"


@pytest.mark.parametrize(
    "change",
    [
        {"isin": "INE000X01007"},
        {"isin": None},
        {"isin": "US0378331005"},
        {"product": "MIS"},
        {"exchange": "NFO"},
        {"tradingsymbol": "<script>"},
        {"discrepancy": True},
        {"currency": "USD"},
        {"quantity": -1},
        {"quantity": False},
        {"quantity": 1.5},
        {"quantity": "2"},
        {"quantity": 10**15},
        {"t1_quantity": None},
        {"short_quantity": 1},
        {"collateral_quantity": 3},
        {"realised_quantity": 3},
        {"used_quantity": -1},
        {"mtf": {"quantity": 2}},
        {"mtf": None},
        {"mtf": {}},
        {"pnl": 99},
        {"pnl": None},
    ],
)
def test_flag_mismatched_or_unsupported(change):
    a, b = holdings("balanced")
    result = reconcile([dict(a, **change), b])
    assert result["count"] == 2 and result["flagged"] == 1 and result["gain"] is None
    if "pnl" not in change and "discrepancy" not in change:
        assert result["included"] == 1 and result["value"] == "375.00"
        assert result["rows"][0]["exclusions"] and result["rows"][0]["weight"] is None


@pytest.mark.parametrize(
    "bad",
    [
        0,
        -1,
        None,
        True,
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("1e100000"),
        Decimal("1e-100000"),
        "75",
    ],
)
def test_partial_values_never_fill_missing(bad):
    a, b = holdings("balanced")
    result = reconcile([a, dict(b, last_price=bad)])
    assert result["priced"] == 1 and result["value"] == "240.00"
    assert result["gain"] is result["rows"][1]["price"] is result["rows"][1]["weight"] is None
    result = reconcile([dict(b, average_price=bad)])
    assert result["costed"] == 0 and result["invested"] is result["gain"] is None
    json.dumps(result, allow_nan=False)


def test_account_for_every_row_including_duplicates_and_unreadable():
    a, b = holdings("balanced")
    result = reconcile([a, dict(a, exchange="BSE"), b, {}, None, 42, ["private"]])
    assert result["count"] == 7 and result["included"] == 1 and result["flagged"] == 6
    assert [r["index"] for r in result["rows"]] == list(range(1, 8))
    assert result["value"] == "375.00"
    assert "private" not in json.dumps(result)
    assert (
        reconcile([a, dict(b, exchange="NSE", tradingsymbol=a["tradingsymbol"])])["included"] == 0
    )
    assert reconcile([a, dict(b, tradingsymbol=a["tradingsymbol"])])["included"] == 2


def test_empty_and_unpriced():
    assert reconcile([])["count"] == 0
    result = reconcile([dict(x, last_price=None) for x in holdings("balanced")])
    assert result["value"] is result["gain"] is None and result["priced"] == 0
    assert all(row["weight"] is None for row in result["rows"])
