import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import local_runtime
from app.db.database import Base
from app.models.user import User
from app.models.portfolio import Portfolio, Holding


def test_seed_is_idempotent_and_preserves_existing_data():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        local_runtime.seed(session)
        session.query(Holding).first().quantity = 99
        local_runtime.seed(session)
        assert session.query(User).count() == 2
        assert session.query(Portfolio).count() == 2
        assert session.query(Holding).count() == 2
        assert session.query(Holding).first().quantity == 99
        assert len({p.user_id for p in session.query(Portfolio)}) == 2
        assert all(
            p.source == "mock" and p.data_classification == "synthetic"
            for p in session.query(Portfolio)
        )
        assert all(h.currency == "INR" and h.current_price is None for h in session.query(Holding))
    engine.dispose()


def test_seed_relabels_only_identified_legacy_fixture():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        user = User(supabase_user_id="00000000-0000-4000-8000-000000000001")
        session.add(user)
        session.flush()
        fixture = Portfolio(
            user_id=user.id, name="Synthetic INR 1", source="manual",
            description="Synthetic W1 fixture, not market data",
        )
        unrelated = Portfolio(
            user_id=user.id, name="Other manual", source="manual",
            description="User-supplied position",
        )
        session.add_all([unrelated, fixture])
        session.flush()
        fixture_id, unrelated_id = fixture.id, unrelated.id
        local_runtime.seed(session)
        assert session.get(Portfolio, fixture_id).source == "mock"
        assert session.get(Portfolio, fixture_id).data_classification == "synthetic"
        assert session.get(Portfolio, unrelated_id).source == "manual"
        assert session.get(Portfolio, unrelated_id).data_classification == "unknown"
    engine.dispose()


@pytest.mark.parametrize("bad", [None, "environment", "region", "database", "identity", "optin"])
def test_local_guard(monkeypatch, bad):
    config = SimpleNamespace(APP_ENV="test", AUTH_ENABLED=True,
                             DATABASE_URL="postgresql+psycopg2://p_insight:p_insight@postgres/p_insight",
                             SUPABASE_URL="http://identity.invalid", SUPABASE_JWT_SECRET="")
    monkeypatch.setenv("PINSIGHT_SYNTHETIC_ONLY", "true")
    monkeypatch.setenv("PINSIGHT_DATA_REGION", "local-synthetic")
    if bad == "environment":
        config.APP_ENV = "production"
    elif bad == "region":
        monkeypatch.setenv("PINSIGHT_DATA_REGION", "singapore")
    elif bad == "database":
        config.DATABASE_URL = "postgresql://user:password@remote/real"
    elif bad == "identity":
        config.AUTH_ENABLED = False
    elif bad == "optin":
        monkeypatch.delenv("PINSIGHT_SYNTHETIC_ONLY")
    monkeypatch.setattr(local_runtime, "settings", config)
    if bad:
        with pytest.raises(RuntimeError):
            local_runtime.validate_local()
    else:
        local_runtime.validate_local()


def test_reset_requires_confirmation(monkeypatch):
    path = Path(__file__).resolve().parents[2] / "scripts/local_runtime.py"
    spec = importlib.util.spec_from_file_location("runtime_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls = []
    monkeypatch.setattr(module, "run", lambda *args: calls.append(args))
    monkeypatch.setattr("sys.argv", ["runtime", "reset"])
    with pytest.raises(SystemExit):
        module.main()
    assert calls == []


def test_up_rebuilds_one_off_migration_and_seed_images(monkeypatch):
    path = Path(__file__).resolve().parents[2] / "scripts/local_runtime.py"
    spec = importlib.util.spec_from_file_location("runtime_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls = []
    monkeypatch.setattr(module, "run", lambda *args: calls.append(args))
    monkeypatch.setattr("sys.argv", ["runtime", "up"])
    module.main()
    assert calls == [
        ("config", "--quiet"),
        ("build",),
        ("up", "-d", "--wait", "postgres"),
        ("run", "--build", "--rm", "migrate"),
        ("run", "--build", "--rm", "seed"),
        ("up", "-d", "--wait", "api", "worker"),
    ]


def test_check_verifies_host_api_and_fails_closed(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[2] / "scripts/local_runtime.py"
    spec = importlib.util.spec_from_file_location("runtime_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "run", lambda *_args: None)
    monkeypatch.setattr("sys.argv", ["runtime", "check"])
    calls = []

    def unavailable(url, timeout):
        calls.append((url, timeout))
        raise OSError("host API unavailable")

    monkeypatch.setattr(module, "urlopen", unavailable)
    with pytest.raises(OSError, match="host API unavailable"):
        module.main()
    assert calls == [("http://127.0.0.1:58000/readiness", 5)]
    assert '"passed": false' in (tmp_path / ".local-reports" / "w1.json").read_text()


@pytest.mark.parametrize("stage,failed,expected", [("w1", False, 0), ("w1", True, 1), ("w4", False, 0), ("w5", False, 0), ("w5", True, 1), ("w6", False, 0), ("w6", True, 1), ("w7", False, 0), ("w7", True, 1), ("audit", False, 0), ("audit", True, 1), ("w8", False, 0), ("w8", True, 1), ("core", False, 1)])
def test_gate_fails_closed_and_redacts_output(monkeypatch, tmp_path, stage, failed, expected):
    path = Path(__file__).resolve().parents[2] / "scripts/check_workable_core.py"
    spec = importlib.util.spec_from_file_location("gate_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr("sys.argv", ["gate", "--stage", stage])
    monkeypatch.setattr(module.subprocess, "check_output", lambda *_a, **_kw: "test-sha")
    monkeypatch.setattr(module.subprocess, "run", lambda *_a, **_kw:
                        SimpleNamespace(returncode=int(failed), stdout="PRIVATE_INPUT", stderr="PRIVATE_INPUT"))
    assert module.main() == expected
    report = next((tmp_path / ".local-reports").glob("*.json")).read_text()
    assert "PRIVATE_INPUT" not in report


def test_w1_artifact_is_explicit_and_runtime_networks_are_scoped():
    import yaml
    root = Path(__file__).resolve().parents[2]
    ci = yaml.safe_load((root / ".github/workflows/ci.yml").read_text())
    artifact = next(s for s in ci["jobs"]["backend"]["steps"]
                    if s.get("name") == "Retain sanitized W1 report")
    assert artifact["with"]["path"].splitlines() == [".local-reports/w1.json", ".local-reports/gate-latest.json"]
    w4_artifact = next(s for s in ci['jobs']['backend']['steps']
                       if s.get('name') == 'Retain sanitized W4 import report')
    assert w4_artifact['with']['path'] == '.local-reports/w4.json'
    assert w4_artifact['uses'] == artifact['uses']
    assert w4_artifact['with']['retention-days'] == 14
    assert w4_artifact['if'] == 'always()'
    w5_artifact = next(s for s in ci['jobs']['backend']['steps']
                       if s.get('name') == 'Retain sanitized W5 durable jobs report')
    assert w5_artifact['with']['path'] == '.local-reports/w5.json'
    assert w5_artifact['uses'] == artifact['uses']
    assert w5_artifact['with']['retention-days'] == 14
    assert w5_artifact['if'] == 'always()'
    w6_artifact = next(s for s in ci['jobs']['backend']['steps']
                       if s.get('name') == 'Retain sanitized W6 provider report')
    assert w6_artifact['with']['path'] == '.local-reports/w6.json'
    assert w6_artifact['uses'] == artifact['uses']
    assert w6_artifact['with']['retention-days'] == 14
    assert w6_artifact['if'] == 'always()'
    w8_artifact = next(s for s in ci['jobs']['backend']['steps']
                       if s.get('name') == 'Retain sanitized W8 browser report')
    assert w8_artifact['with']['path'] == '.local-reports/w8.json'
    assert w8_artifact['uses'] == artifact['uses']
    assert w8_artifact['if'] == 'always()'
    screenshots = next(s for s in ci['jobs']['backend']['steps']
                       if s.get('name') == 'Retain synthetic W8 screenshots')
    assert screenshots['with']['path'].splitlines() == [
        '.local-reports/w8-screenshots/desktop-upload.png',
        '.local-reports/w8-screenshots/desktop-holdings.png',
        '.local-reports/w8-screenshots/mobile-upload.png',
        '.local-reports/w8-screenshots/mobile-holdings.png',
    ]
    assert screenshots['if'] == 'success()'
    assert screenshots['with']['if-no-files-found'] == 'error'
    for label, paths in {
        'Retain sanitized W9 rehearsal reports': ['.local-reports/w9.json', '.local-reports/w9-browser.json'],
        'Retain synthetic W9 account screenshots': ['.local-reports/w9-screenshots/desktop-account.png', '.local-reports/w9-screenshots/mobile-account.png'],
    }.items():
        entry = next(s for s in ci['jobs']['backend']['steps'] if s.get('name') == label)
        assert entry['with']['path'].splitlines() == paths
        assert entry['uses'] == artifact['uses']
        assert entry['with']['if-no-files-found'] == 'error'
        assert entry['with']['retention-days'] == 14
        assert entry['if'] == ('always()' if 'reports' in label else 'success()')
    compose = yaml.safe_load((root / "compose.w1.yml").read_text())
    assert compose["networks"]["private"]["internal"] is True
    assert "ports" not in compose["services"]["postgres"]
    assert "ports" not in compose["services"]["worker"]
    assert compose["services"]["api"]["ports"] == ["127.0.0.1:58000:8000"]
    assert compose["services"]["api"]["environment"]["AUTH_ENABLED"] == "true"


@pytest.mark.parametrize('case', ['clean-source', 'changed-source', 'wrong-tree', 'invalid-sha'])
def test_w4_evidence_checks_tracked_source_and_expected_tree(monkeypatch, case):
    path = Path(__file__).resolve().parents[2] / 'scripts/check_w4_import.py'
    spec = importlib.util.spec_from_file_location('w4_acceptance_cli', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected = 'c' * 40 if case != 'invalid-sha' else 'not-a-commit'
    def fake_run(command):
        if command[1:3] == ['status', '--porcelain']:
            output = '?? .runtime-check/\n'
        elif command[1:3] == ['diff', '--name-only']:
            output = 'backend/app/main.py' if case == 'changed-source' else ''
        elif command[-1] == 'HEAD':
            output = 'a' * 40
        elif command[-1] == 'HEAD^{tree}':
            output = 'b' * 40
        else:
            output = ('d' if case == 'wrong-tree' else 'b') * 40
        return SimpleNamespace(stdout=output)
    monkeypatch.setattr(module, 'run', fake_run)
    if case == 'clean-source':
        identity = module.checkout_identity(expected_commit=expected, require_clean=True)
        assert identity['dirty'] is True
        assert identity['tracked_source_dirty'] is False
        assert identity['expected_commit'] == expected
    else:
        with pytest.raises(RuntimeError):
            module.checkout_identity(expected_commit=expected, require_clean=True)


@pytest.mark.parametrize('exited', [True, False])
def test_w9_process_exit_race_never_masks_a_live_permission_failure(monkeypatch, exited):
    from unittest.mock import Mock
    path = Path(__file__).resolve().parents[2] / 'scripts/check_w9_rehearsal.py'
    monkeypatch.syspath_prepend(str(path.parent))
    spec = importlib.util.spec_from_file_location('w9_rehearsal_processes', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    process = Mock(pid=12345)
    process.poll.side_effect = [None, 0 if exited else None]
    def race(*_args):
        raise PermissionError('process group exited during signal')
    monkeypatch.setattr(module.os, 'killpg', race)
    if exited:
        module.stop_owned_process(process, kill=True)
        process.wait.assert_called_once()
    else:
        with pytest.raises(PermissionError):
            module.stop_owned_process(process, kill=True)
        process.wait.assert_not_called()
