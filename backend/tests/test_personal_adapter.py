"""Personal-use price and history adapter: local dev only, never a customer feed."""
from datetime import date, timedelta

import pytest

from app.core.config import Settings, settings
from app.market_data.contracts import Observation, unavailable

HOLDINGS = [
    {"ticker": "TCS", "quantity": 2},
    {"ticker": "INFY", "quantity": 3},
]


def _series(start_price, days=30):
    first = date(2026, 11, 2)
    return [(first + timedelta(days=i), start_price + i) for i in range(days)]


@pytest.fixture
def personal_on(monkeypatch):
    for key, value in dict(
        APP_ENV="development",
        PERSONAL_LOCAL_FEED_ENABLED=True,
        LIVE_API_ENABLED=True,
        JOB_PROVIDER_MODE="personal",
    ).items():
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setattr(settings, "EXTERNAL_PROVIDER_INTEGRATION_ENABLED", False)

    from app.market_data.adapters import personal

    monkeypatch.setattr(
        personal,
        "fetch_daily_closes",
        lambda symbols: {"TCS.NS": _series(3000), "INFY.NS": _series(1500)},
    )


def test_job_mode_personal_requires_the_personal_flag():
    with pytest.raises(ValueError, match="Personal"):
        Settings(_env_file=None, APP_ENV="development", JOB_PROVIDER_MODE="personal")
    ok = Settings(
        _env_file=None,
        APP_ENV="development",
        JOB_PROVIDER_MODE="personal",
        PERSONAL_LOCAL_FEED_ENABLED=True,
    )
    assert ok.JOB_PROVIDER_MODE == "personal"


def test_adapter_refused_when_the_gate_is_closed(monkeypatch):
    from app.market_data.adapters import adapter_for

    monkeypatch.setattr(settings, "PERSONAL_LOCAL_FEED_ENABLED", False)
    with pytest.raises(ValueError):
        adapter_for("personal", HOLDINGS)


def test_price_is_last_close_labelled_personal_feed(personal_on):
    from app.market_data.adapters import adapter_for

    point = adapter_for("personal", HOLDINGS).price(HOLDINGS[0])
    assert point.value == 3029
    assert (point.source, point.quality, point.timestamp_kind) == ("personal_feed", "available", "market")
    assert point.currency == "INR" and point.as_of.tzinfo is not None


def test_history_is_one_observation_per_day(personal_on):
    from app.market_data.adapters import adapter_for

    rows = adapter_for("personal", HOLDINGS).history(HOLDINGS[1])
    assert len(rows) == 30
    assert {o.kind for o in rows} == {"history"} and rows[0].value == 1500
    assert all(o.source == "personal_feed" for o in rows)


def test_missing_symbol_is_unavailable_not_invented(personal_on):
    from app.market_data.adapters import adapter_for

    other = {"ticker": "NOSUCH", "quantity": 1}
    adapter = adapter_for("personal", HOLDINGS + [other])
    point = adapter.price(other)
    assert point.value is None and point.quality == "provider_failed"
    assert adapter.history(other)[0].value is None


def test_profile_fundamentals_and_peers_stay_unavailable(personal_on):
    from app.market_data.adapters import adapter_for

    adapter = adapter_for("personal", HOLDINGS)
    for call in (adapter.profile, adapter.fundamentals, adapter.peers):
        assert call(HOLDINGS[0]).value is None
    assert adapter.resolve(HOLDINGS[0]).value["exchange"] == "NSE"


@pytest.mark.parametrize("quality", ["synthetic", "uploaded_current_price", "stale"])
def test_personal_source_cannot_wear_another_quality(quality):
    with pytest.raises(ValueError):
        Observation(
            ticker="TCS", kind="price", value=1.0, currency="INR", unit="INR/share",
            as_of="2026-12-01T00:00:00+00:00", timestamp_kind="market", source="personal_feed",
            quality=quality, coverage=1, metric="close",
        )


def test_stage_results_pass_validation_and_build_portfolio_history(personal_on):
    from app.jobs_executor import execute_stage
    from app.services.job_effects import validate_result

    prices = validate_result("prices", execute_stage("prices", HOLDINGS, "personal"))
    assert prices["source"] == "personal"
    assert {p["ticker"]: p["current_price"] for p in prices["patches"]} == {"TCS": 3029, "INFY": 1529}
    history = validate_result("history", execute_stage("history", HOLDINGS, "personal"))
    assert len(history["history"]) == 30
    assert history["history"][0]["total_value"] == 2 * 3000 + 3 * 1500


def test_enrichment_is_partial_and_labelled_disabled(personal_on):
    from app.jobs_executor import execute_stage
    from app.services.job_effects import validate_result

    result = validate_result("enrichment", execute_stage("enrichment", HOLDINGS, "personal"))
    assert (result["state"], result["reason"]) == ("partial", "provider_disabled")


def test_personal_results_rejected_when_the_gate_closes(personal_on, monkeypatch):
    from app.jobs_executor import execute_stage
    from app.services.job_effects import validate_result

    result = execute_stage("prices", HOLDINGS, "personal")
    monkeypatch.setattr(settings, "PERSONAL_LOCAL_FEED_ENABLED", False)
    with pytest.raises(ValueError):
        validate_result("prices", result)
    with pytest.raises(Exception):
        execute_stage("prices", HOLDINGS, "personal")
    assert unavailable("TCS", "price").source == "offline"


def test_a_year_of_history_for_ten_holdings_fits_the_result_limits(personal_on, monkeypatch):
    from app.jobs_executor import execute_stage
    from app.market_data.adapters import personal
    from app.services.job_effects import validate_result

    holdings = [{"ticker": f"STK{i}", "quantity": 1} for i in range(10)]
    monkeypatch.setattr(
        personal, "fetch_daily_closes",
        lambda symbols: {f"STK{i}.NS": _series(100 + i, days=250) for i in range(10)},
    )
    result = validate_result("history", execute_stage("history", holdings, "personal"))
    assert result["state"] == "succeeded"
    assert len(result["observations"]) == 2500


def test_history_source_reports_the_personal_feed_so_quant_can_use_it(personal_on):
    from app.data_providers.uploaded_provider import history_source
    from app.market_data.adapters import adapter_for

    rows = adapter_for("personal", HOLDINGS).history(HOLDINGS[0])
    assert history_source(rows) == "personal_feed"
    assert history_source([]) == "unavailable"
    assert history_source([unavailable("TCS", "history")]) == "unavailable"


def test_personal_available_price_is_a_trusted_live_status_for_analytics():
    from app.data_providers.uploaded_provider import holding_price_status
    from app.services.price_enrichment_service import TRUSTED_PRICE_STATUSES

    assert holding_price_status("available") in TRUSTED_PRICE_STATUSES
    for quality in ("uploaded_current_price", "synthetic", "stale", "missing", "provider_failed"):
        assert holding_price_status(quality) == quality
