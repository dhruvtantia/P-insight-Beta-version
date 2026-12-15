from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from starlette.testclient import TestClient

from app.models.portfolio import Portfolio, Holding
from app.models.revision import PortfolioRevision
from app.models.user import User
from app.services.revision_service import (
    RevisionService,
    RevisionConflict,
    RevisionProjectionMismatch,
)
from broker_preview import server, samples
from broker_preview.access import ORIGIN
from broker_preview.holdings import reconcile
from broker_preview.storage import MockPortfolio, Conflict, ACCOUNT


@pytest.fixture
def store(tmp_path):
    return MockPortfolio(tmp_path / "mock.db")


def report(case):
    return dict(reconcile(samples.holdings(case)), id=uuid4().hex)


def browser(store, personal=None):
    return TestClient(
        server.make_app(personal, {}, store),
        base_url=ORIGIN,
        follow_redirects=False,
        headers={"Origin": ORIGIN, "X-Preview": "1"},
    )


def post(client, name, **data):
    return client.post("/kite/" + name, json=data)


def preview(client, case):
    target = post(client, "start", case=case, consent=True).json()["target"]
    state = parse_qs(urlsplit(target).query)["state"][0]
    callback = post(client, "sample", state=state, allow=True).json()["target"]
    assert client.get(callback).status_code == 303
    return post(client, "view").json()


def approval(view):
    return dict(confirmed=True, id=view["report"]["id"], count=2, matched=[1, 2])


def test_complete_session_and_process_restart(store, tmp_path):
    with browser(store) as c:
        post(c, "open")
        first = preview(c, "balanced")
        assert first["plan"]["version"] == 0 and store.read() is None
        for wrong in (dict(confirmed=False), dict(count=1), dict(matched=[1, 1]), dict(id="wrong")):
            assert post(c, "save", **(approval(first) | wrong)).status_code == 409
        assert store.read() is None
        for _ in range(2):
            assert post(c, "save", **approval(first)).status_code == 200
        assert store.read()["version"] == 1
        same = preview(c, "balanced")
        assert same["plan"]["changes"] == []
        assert post(c, "save", **approval(same)).status_code == 200
        assert store.read()["version"] == 1
        changed = preview(c, "changed")
        assert [s.split()[0] for s in changed["plan"]["changes"]] == ["Update", "Remove", "Add"]
        assert post(c, "save", **approval(first)).status_code == 409
        assert store.read()["report"]["value"] == "615.00"
        assert post(c, "save", **approval(changed)).status_code == 200
        post(c, "clear")
        assert post(c, "save", **approval(changed)).status_code == 403
    store.engine.dispose()
    reopened = MockPortfolio(tmp_path / "mock.db")
    with browser(reopened) as c:
        assert post(c, "load").status_code == 403
        post(c, "open")
        assert post(c, "load").status_code == 200
        result = post(c, "view").json()
        assert result["plan"]["version"] == 2
        assert result["report"]["gain"] == "65.00"
        assert result["report"]["value"] == "545.00"
    with Session(reopened.engine) as db:
        assert db.query(Portfolio).count() == 1
        assert db.query(PortfolioRevision).count() == 2
        assert sorted((h.ticker, h.quantity) for h in db.scalars(select(Holding))) == [
            ("SAMPLE-A", 3),
            ("SAMPLE-C", 2),
        ]
        assert db.scalar(text("pragma integrity_check")) == "ok"
        assert not db.execute(text("pragma foreign_key_check")).all()


@pytest.mark.parametrize("case", ["empty", "review", "different", "unavailable"])
def test_reject_overwrite(store, case):
    saved = store.save("balanced", report("balanced"), 0)
    with browser(store) as c:
        post(c, "open")
        view = preview(c, case)
        assert view["plan"] is None
        assert post(c, "save", confirmed=True).status_code == 409
        assert store.read() == saved


def test_private_cannot_load_or_save(store):
    saved = store.save("balanced", report("balanced"), 0)
    with browser(store, samples.SAMPLE) as c:
        post(c, "open", code=samples.SAMPLE.unlock)
        assert post(c, "view").json()["saved"] is None
        for operation in ("load", "save"):
            assert post(c, operation).status_code == 409
    assert store.read() == saved


@pytest.mark.parametrize("initial", [True, False])
def test_transaction_failure_rolls_back_source_revision_and_rows(store, initial, monkeypatch):
    old = None if initial else store.save("balanced", report("balanced"), 0)
    original = RevisionService.accept

    def abort(*a, **kw):
        original(*a, **kw)
        raise RuntimeError("deliberate interruption")

    monkeypatch.setattr(RevisionService, "accept", abort)
    with browser(store) as c:
        post(c, "open")
        result = post(c, "save", **approval(preview(c, "changed")))
        assert result.status_code == 503 and "deliberate" not in result.text
    assert store.read() == old
    with Session(store.engine) as db:
        for table in ("portfolios", "portfolio_revisions", "source_objects", "source_blobs"):
            assert db.scalar(text("select count(*) from " + table)) == int(not initial)


def test_race_and_stale_version(store):
    def attempt(case):
        try:
            return store.save(case, report(case), 0)
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = [w for w in pool.map(attempt, ["balanced", "changed"]) if w]
    assert winners == [store.read()]
    assert winners[0]["version"] == 1


def test_tampering_and_unrelated_portfolios(store):
    with Session(store.engine) as db, db.begin():
        u = User(supabase_user_id="other")
        db.add(u)
        db.flush()
        db.add(
            Portfolio(
                name="other",
                user_id=u.id,
                source="broker",
                source_metadata=ACCOUNT,
                data_classification="synthetic",
            )
        )
        db.add(Portfolio(name="untouched", source="manual"))
    with pytest.raises(Conflict):
        store.save("changed", report("balanced"), 0)
    assert store.read() is None
    for index, case in enumerate(("balanced", "changed", "balanced")):
        assert store.save(case, report(case), index)["version"] == index + 1
    with Session(store.engine) as db, db.begin():
        assert db.query(Portfolio).count() == 3
        assert all(
            p.active_revision_id is None
            for p in db.query(Portfolio).filter(Portfolio.name != "Zerodha sample")
        )
        db.execute(text("update holdings set quantity=77"))
    with pytest.raises(RevisionProjectionMismatch):
        store.read()


def test_source_integrity(store):
    store.save("balanced", report("balanced"), 0)
    with store.engine.begin() as db:
        db.execute(text("update source_blobs set content=x'0001'"))
    with pytest.raises(RevisionConflict):
        store.save("changed", report("changed"), 1)


def test_price_drift_fails_closed(store):
    store.save("balanced", report("balanced"), 0)
    with store.engine.begin() as db:
        db.execute(text("update holdings set current_price=0"))
    with pytest.raises(Conflict):
        store.read()


def test_restart_after_process_stops_mid_sync(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    path = tmp_path / "recovery.db"
    script = """
import os, sys
from pathlib import Path
from broker_preview.storage import MockPortfolio, RevisionService, reconcile, samples
db=MockPortfolio(Path(sys.argv[1]))
case=sys.argv[2]
if case=='changed':
    accept=RevisionService.accept
    def interrupt(*args, **kwargs):
        accept(*args, **kwargs)
        os._exit(73)
    RevisionService.accept=interrupt
db.save(case,dict(reconcile(samples.holdings(case)),id=case),int(case=='changed'))
"""
    for case, code in (("balanced", 0), ("changed", 73)):
        result = subprocess.run(
            [sys.executable, "-c", script, str(path), case],
            cwd=Path(__file__).resolve().parents[1],
            timeout=30,
        )
        assert result.returncode == code
    recovered = MockPortfolio(path)
    assert recovered.read()["version"] == 1
    assert recovered.read()["report"]["value"] == "615.00"
    assert recovered.save("changed", report("changed"), 1)["version"] == 2
