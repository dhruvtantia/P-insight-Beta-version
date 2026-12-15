"""Account for every Kite row. An apparently complete response still needs owner comparison."""
import re
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal, localcontext

from app.ingestion.identifiers import valid_indian_isin

PAISA = Decimal("0.01")


def _money(value):
    return format(value.quantize(PAISA, rounding=ROUND_HALF_UP), "f") if value is not None else None


def _number(value, *, signed=False):
    if type(value) not in (Decimal, int, float):
        return None
    number = Decimal(str(value))
    if (
        not number.is_finite()
        or number.adjusted() > 14
        or number.as_tuple().exponent < -24
        or (not signed and number <= 0)
    ):
        return None
    return number


def _units(value):
    return (
        value
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 10**12
        else None
    )


def _text(value, pattern):
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else ""


def _row(index, raw):
    row = raw if isinstance(raw, dict) else {}
    reasons = []
    notices = []
    symbol = _text(row.get("tradingsymbol"), r"[A-Z0-9&_. -]{1,40}").strip()
    exchange = _text(row.get("exchange"), r"[A-Z]{2,10}")
    isin = _text(row.get("isin"), r"[A-Z0-9]{1,16}")
    if not symbol or not valid_indian_isin(isin):
        reasons.append("Check the symbol and Indian ISIN.")
    if (
        exchange not in ("NSE", "BSE")
        or row.get("product") != "CNC"
        or row.get("currency", "INR") != "INR"
        or not isin.startswith(("INE", "INF"))
    ):
        reasons.append("Outside the INR delivery comparison. Check instrument and segment.")
    settled, pending, pledged, used, delivered = (
        _units(row.get(key))
        for key in (
            "quantity",
            "t1_quantity",
            "collateral_quantity",
            "used_quantity",
            "realised_quantity",
        )
    )
    quantity = settled + pending if settled is not None and pending is not None else None
    if None in (quantity, pledged, used, delivered) or _units(row.get("short_quantity", 0)) != 0:
        reasons.append("Missing, short or invalid units. Check settlement.")
    elif quantity == 0:
        reasons.append("No remaining units. Check sales or transfers.")
    elif pledged > quantity or delivered not in (settled, settled + used):
        reasons.append("Quantity fields disagree. Check delivery and collateral.")
    mtf = row.get("mtf")
    funded = _units(mtf.get("quantity")) if isinstance(mtf, dict) else None
    if funded is None or _units(mtf.get("used_quantity", 0)) is None:
        reasons.append("Cannot verify margin funding.")
    elif funded or mtf.get("used_quantity"):
        reasons.append("Margin funding requires separate reconciliation.")
    if row.get("discrepancy") is not False:
        notices.append("Cost discrepancy or missing status. Verify cost with Kite.")
        cost = None
    else:
        cost = _number(row.get("average_price"))
        if cost is None:
            notices.append("Average cost unavailable.")
    price = _number(row.get("last_price"))
    if price is None:
        notices.append("Last price unavailable.")
    pnl = _number(row.get("pnl"), signed=True)
    if quantity and price and cost:
        if pnl is None:
            notices.append("Kite P&L unavailable for comparison.")
        elif abs(pnl - (price - cost) * quantity) > PAISA:
            notices.append("P&L differs by more than ₹0.01. Compare units, cost and quote time.")
    return dict(
        index=index,
        symbol=symbol,
        exchange=exchange,
        isin=isin,
        settled=settled,
        delivered=delivered,
        pending=pending,
        pledged=pledged,
        sold=used,
        funded=funded,
        quantity=quantity,
        cost=cost,
        price=price,
        brokerGain=_money(pnl),
        exclusions=reasons,
        notes=notices,
    )


def reconcile(raw_rows: list) -> dict:
    with localcontext() as ctx:
        ctx.prec = 64
        rows = [_row(i, raw) for i, raw in enumerate(raw_rows, 1)]
        identities = Counter(row["isin"] for row in rows if row["isin"])
        listings = Counter((row["exchange"], row["symbol"]) for row in rows if row["symbol"])
        invested = value = Decimal(0)
        priced = costed = included = 0
        for row in rows:
            if identities[row["isin"]] > 1 or listings[row["exchange"], row["symbol"]] > 1:
                row["exclusions"].append("Duplicate ISIN or listing. Check both rows.")
            basis = market = gain = None
            if not row["exclusions"]:
                included += 1
                if row["cost"] is not None:
                    costed += 1
                    basis = row["quantity"] * row["cost"]
                    invested += basis
                if row["price"] is not None:
                    priced += 1
                    market = row["quantity"] * row["price"]
                    value += market
                if market is not None and basis is not None:
                    gain = market - basis
            row.update(invested=_money(basis), value=market, gain=_money(gain))
        for row in rows:
            market = row["value"]
            row["weight"] = _money(100 * market / value) if market is not None else None
            row["value"] = _money(market)
            for key in ("price", "cost"):
                if row[key] is not None:
                    row[key] = format(row[key], "f")
        flagged = sum(bool(row["notes"] or row["exclusions"]) for row in rows)
        return dict(
            rows=rows,
            count=len(rows),
            included=included,
            flagged=flagged,
            priced=priced,
            costed=costed,
            invested=_money(invested) if costed else None,
            value=_money(value) if priced else None,
            gain=_money(value - invested) if rows and not flagged else None,
        )
