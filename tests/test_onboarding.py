"""Setup saves what the founder owns, refuses secrets, and authorizes nothing."""

import pytest

from db.models import AccountLane
from db.session import get_db_session, init_db
from services import onboarding
from services.institution import DaleoBanks


def _answers(**change):
    base = {"accounts": [
        {"platform": "youtube", "handle": "@uniimente", "language": "en", "owned": True},
        {"platform": "x", "handle": "example_x", "language": "es", "owned": True}],
        "destination": "newsletter", "budget_ceiling": 25}
    return {**base, **change}


@pytest.fixture
def path(tmp_path):
    return str(tmp_path / "founder_declaration.yaml")


def test_first_run_then_saved_answers_round_trip(path):
    assert onboarding.status(path)["complete"] is False
    onboarding.save(_answers(), path)
    state = onboarding.status(path)
    assert state["complete"] and [s["done"] for s in state["steps"]] == [True, True, True, False]
    assert "example_x" not in str(state) and "newsletter" not in str(state)
    again = onboarding.answers(path)
    assert [a["handle"] for a in again["accounts"]] == ["@uniimente", "@example_x"]
    onboarding.save(again, path)
    assert onboarding.answers(path) == again


@pytest.mark.parametrize("change", [
    {"accounts": [{"platform": "x", "handle": "me@example.com", "owned": True}]},
    {"accounts": [{"platform": "x", "handle": "https://x.com/me", "owned": True}]},
    {"accounts": [{"platform": "x", "handle": "me", "owned": False}]},
    {"accounts": [{"platform": "x", "handle": "me", "owned": True},
                  {"platform": "x", "handle": "@ME", "owned": True}]},
    {"accounts": []},
    {"destination": "password=hunter2"},
    {"budget_ceiling": float("nan")},
    {"budget_ceiling": -1},
    {"source": {"title": "only a title"}},
])
def test_bad_answers_change_nothing(path, change):
    onboarding.save(_answers(), path)
    before = open(path).read()
    with pytest.raises(onboarding.OnboardingError):
        onboarding.save(_answers(**change), path)
    assert open(path).read() == before


def test_accounts_register_shadow_and_a_planned_surface_gets_its_handle(path):
    init_db()
    with get_db_session() as session:
        for lane in session.query(AccountLane).all():
            session.delete(lane)
        from services.institution import Declaration
        DaleoBanks(Declaration.canonical()).bootstrap(session)
        DaleoBanks(onboarding.save(_answers(), path)).bootstrap(session)
        lanes = session.query(AccountLane).all()
        assert sorted((l.platform, l.handle) for l in lanes) == [
            ("x", "@example_x"), ("youtube", "@uniimente")]
        assert {(l.status, l.current_authorization) for l in lanes} == {("SHADOW", "SHADOW_ONLY")}


def test_terminal_interview(path):
    from daleobanks.onboard import interview

    replies = iter(["y", "instagram", "example_ig", "", "y", "", "", "10", "n"])
    assert interview(path, ask=lambda _: next(replies, "n"), say=lambda _: None)
    assert [a["platform"] for a in onboarding.answers(path)["accounts"]] == ["youtube", "instagram"]


def test_api_requires_admin_to_read_or_save_answers():
    from fastapi.testclient import TestClient
    import app as app_module

    client = TestClient(app_module.app)
    assert client.get("/api/onboarding").status_code == 200
    assert client.get("/api/onboarding/answers").status_code in (401, 403)
    assert client.post("/api/onboarding", json=_answers()).status_code in (401, 403)
