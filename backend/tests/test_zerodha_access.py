import getpass

import pytest

from broker_preview import access


def test_exact_callback():
    assert access.CALLBACK == "http://127.0.0.1:8765/kite/callback"


def test_demo_never_prompts_or_uses_env(monkeypatch):
    monkeypatch.setenv("ZERODHA_API_KEY", "ignored")
    monkeypatch.setenv("ZERODHA_API_SECRET", "ignored")
    monkeypatch.setattr(getpass, "getpass", lambda _: pytest.fail("unexpected prompt"))
    assert access.authorize(False) is None


@pytest.mark.parametrize(
    "stdin,stdout,answer", [(False, True, ""), (True, False, ""), (True, True, "yes")]
)
def test_refuse_before_secrets(monkeypatch, stdin, stdout, answer):
    monkeypatch.setattr(access.sys.stdin, "isatty", lambda: stdin)
    monkeypatch.setattr(access.sys.stdout, "isatty", lambda: stdout)
    monkeypatch.setattr("builtins.input", lambda _: answer)
    monkeypatch.setattr(getpass, "getpass", lambda _: pytest.fail("unexpected prompt"))
    with pytest.raises(ValueError):
        access.authorize(True)


@pytest.mark.parametrize("field", ["key", "secret", "owner"])
@pytest.mark.parametrize("bad", ["", " ", "abcd:abcd", "leakme\n", "a" * 300])
def test_reject_invalid_inputs_without_echo(field, bad):
    fields = dict(key="sampleKey", secret="sampleSecret", owner="AB0001")
    fields[field] = bad
    with pytest.raises(ValueError, match="Check the Kite") as error:
        access.Personal(**fields)
    assert "leakme" not in str(error.value)


def test_private_uses_hidden_input_and_distinct_browser_code(monkeypatch, capsys):
    monkeypatch.setattr(access.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(access.sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "INDIA PERSONAL")
    fields = iter(["sampleKey", "sampleSecret", "ab0001"] * 2)
    monkeypatch.setattr(getpass, "getpass", lambda _: next(fields))
    profile = access.authorize(True)
    assert profile.owner == "AB0001"
    assert access.authorize(True).unlock != profile.unlock
    output = repr(profile) + capsys.readouterr().out
    assert all(
        value not in output
        for value in [profile.key, profile.secret, profile.owner, profile.unlock]
    )

    def cannot_hide(_):
        raise getpass.GetPassWarning()

    monkeypatch.setattr(getpass, "getpass", cannot_hide)
    with pytest.raises(ValueError, match="Hidden input"):
        access.authorize(True)
