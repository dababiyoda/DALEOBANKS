"""The onboarding identity check reads only, refuses when armed, and never
echoes a secret."""
from types import SimpleNamespace

import pytest

from config import get_config
from scripts import verify_x_identity as tool

SECRET = "super-secret-token-value"


@pytest.fixture
def creds(monkeypatch):
    config = get_config()
    for name in tool.NAMES:
        monkeypatch.setattr(config, name, SECRET)
    monkeypatch.setattr(config, "LIVE", False)


def test_reports_the_account_id_from_one_read(creds, monkeypatch, capsys):
    calls = []

    class FakeTweepy:
        def __init__(self, **kwargs):
            pass

        def get_me(self):
            calls.append("get_me")
            return SimpleNamespace(data=SimpleNamespace(id=1234567890))

        def create_tweet(self, **kwargs):  # pragma: no cover - must never run
            raise AssertionError("write attempted")

    import services.x_client as xc
    monkeypatch.setattr(xc.tweepy, "Client", FakeTweepy)
    assert tool.main() == 0
    out = capsys.readouterr()
    assert "1234567890" in out.out and calls == ["get_me"]
    assert SECRET not in out.out + out.err


def test_refuses_while_armed(creds, monkeypatch, capsys):
    monkeypatch.setattr(get_config(), "LIVE", True)
    assert tool.main() == 2
    assert SECRET not in capsys.readouterr().err


def test_names_missing_credentials_without_values(monkeypatch, capsys):
    config = get_config()
    for name in tool.NAMES:
        monkeypatch.setattr(config, name, "")
    monkeypatch.setattr(config, "LIVE", False)
    assert tool.main() == 1
    assert "X_API_KEY" in capsys.readouterr().err
