"""Health endpoints: the public probe stays minimal (no oracle for arming,
crisis, or tamper state); the authenticated safety endpoint answers the
operator's real question — is this thing safe right now?"""

from services.ledger import DecisionLedger, set_shared_instances, reset_shared_instances
import pytest

_SAFETY_FIELDS = {"live", "crisis_paused", "crisis_reason", "ledger_ok", "ledger_broken_at"}


async def test_public_health_is_minimal_no_oracle(tmp_path):
    set_shared_instances(ledger=DecisionLedger(path=str(tmp_path / "l.jsonl")))
    try:
        import app as app_module

        response = await app_module.health_check()
        assert response["ok"] is True
        assert "timestamp" in response
        # No arming, crisis, or ledger-tamper state on the public surface.
        assert _SAFETY_FIELDS.isdisjoint(response.keys())
    finally:
        reset_shared_instances()


async def test_safety_endpoint_reports_safe_runtime_status(tmp_path):
    ledger = DecisionLedger(path=str(tmp_path / "ledger.jsonl"))
    ledger.record("boot", {})
    set_shared_instances(ledger=ledger)
    try:
        import app as app_module

        response = await app_module.health_safety()
        assert response["ok"] is True
        assert response["live"] is False  # the safe default, reported honestly
        assert response["crisis_paused"] in (True, False, None)
        assert response["ledger_ok"] is True
        assert response["ledger_broken_at"] is None
    finally:
        reset_shared_instances()


async def test_safety_endpoint_reports_broken_ledger_chain(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger = DecisionLedger(path=str(path))
    ledger.record("boot", {})
    ledger.record("second", {})
    # Corrupt the chain: tamper with the first entry on disk.
    lines = path.read_text().splitlines()
    lines[0] = lines[0].replace("boot", "tampered")
    path.write_text("\n".join(lines) + "\n")
    set_shared_instances(ledger=DecisionLedger(path=str(path)))
    try:
        import app as app_module

        response = await app_module.health_safety()
        assert response["ledger_ok"] is False  # tampering visible to the admin
    finally:
        reset_shared_instances()


async def test_safety_verdict_tristate(tmp_path):
    """safe_to_operate: true on intact chain, false on broken chain."""
    path = tmp_path / "ledger.jsonl"
    ledger = DecisionLedger(path=str(path))
    ledger.record("boot", {})
    set_shared_instances(ledger=ledger)
    try:
        import app as app_module

        healthy = await app_module.health_safety()
        assert healthy["safe_to_operate"] in (True, None)  # None if crisis unreadable
        if healthy["crisis_paused"] is not None:
            assert healthy["safe_to_operate"] is True

        lines = path.read_text().splitlines()
        lines[0] = lines[0].replace("boot", "tampered")
        path.write_text("\n".join(lines) + "\n")
        set_shared_instances(ledger=DecisionLedger(path=str(path)))
        broken = await app_module.health_safety()
        if broken["crisis_paused"] is not None:
            assert broken["safe_to_operate"] is False  # never a false all-clear
        assert broken["ledger_ok"] is False
    finally:
        reset_shared_instances()


def test_safety_endpoint_requires_admin_role():
    """The safety route must be behind the admin gate, not public."""
    import app as app_module

    routes = {r.path: r for r in app_module.app.routes if hasattr(r, "path")}
    assert "/api/health/safety" in routes
    # The public probe carries no dependencies; the safety route must.
    assert routes["/api/health/safety"].dependant.dependencies
    assert not routes["/api/health"].dependant.dependencies


def test_http_level_auth_enforced(tmp_path):
    """Over real HTTP: the public probe answers 200 with no safety fields;
    the safety endpoint refuses unauthenticated callers outright."""
    from fastapi.testclient import TestClient

    set_shared_instances(ledger=DecisionLedger(path=str(tmp_path / "l.jsonl")))
    try:
        import app as app_module

        client = TestClient(app_module.app)
        public = client.get("/api/health")
        assert public.status_code == 200
        assert _SAFETY_FIELDS.isdisjoint(public.json().keys())

        denied = client.get("/api/health/safety")
        assert denied.status_code in (401, 403)

        bad_token = client.get(
            "/api/health/safety", headers={"Authorization": "Bearer not-a-jwt"}
        )
        assert bad_token.status_code in (401, 403)
    finally:
        reset_shared_instances()


@pytest.mark.parametrize("condition", ["crisis", "violation", "breaker", "heartbeat"])
async def test_known_unsafe_condition_never_reports_safe(tmp_path, monkeypatch, condition):
    import app as app_module
    from services.crisis import CrisisService
    from services.x_client import CircuitBreaker
    from datetime import datetime
    from types import SimpleNamespace
    ledger = DecisionLedger(path=str(tmp_path / "unsafe.jsonl"))
    crisis = CrisisService()
    breakers = {}
    if condition == "crisis":
        crisis.activate(reason="operator investigation")
    elif condition == "violation":
        ledger.record("constitutional_violation", {"reason": "test"})
    elif condition == "breaker":
        breakers["create_tweet"] = CircuitBreaker(failure_count=5, last_failure_time=datetime.now())
    else:
        monkeypatch.setattr(app_module.runner.heartbeat, "_breaker_tripped", True)
    set_shared_instances(ledger=ledger)
    monkeypatch.setattr(app_module.runner, "crisis_service", crisis)
    monkeypatch.setattr(app_module.runner, "x_client", SimpleNamespace(circuit_breakers=breakers))
    try:
        result = await app_module.health_safety()
        assert result["ok"] is True and result["safe_to_operate"] is False
    finally:
        reset_shared_instances()


@pytest.mark.parametrize("condition", ["crisis", "ledger", "breaker", "arming"])
async def test_unreadable_state_is_unknown_and_logged(tmp_path, monkeypatch, condition):
    import app as app_module
    from services import runtime_safety
    from services.crisis import CrisisService
    from types import SimpleNamespace
    from unittest.mock import Mock
    logged = Mock()
    monkeypatch.setattr(runtime_safety.logger, "exception", logged)
    ledger = DecisionLedger(path=str(tmp_path / "unknown.jsonl"))
    set_shared_instances(ledger=ledger)
    crisis = CrisisService()
    monkeypatch.setattr(app_module.runner, "crisis_service", crisis)
    monkeypatch.setattr(app_module.runner, "x_client", SimpleNamespace(circuit_breakers={}))
    def unavailable(*args, **kwargs):
        raise OSError("unavailable test state")
    if condition == "crisis":
        monkeypatch.setattr(crisis, "is_paused", unavailable)
    elif condition == "ledger":
        monkeypatch.setattr(ledger, "verify_chain", unavailable)
    elif condition == "arming":
        monkeypatch.setattr(runtime_safety, "get_config", unavailable)
    else:
        monkeypatch.setattr(app_module.runner, "x_client", None)
    try:
        result = await app_module.health_safety()
        assert result["safe_to_operate"] is None and result["read_errors"]
        assert logged.called and "unreadable" in logged.call_args.args[0]
    finally:
        reset_shared_instances()


async def test_health_read_does_not_reset_breaker_ledger_or_live(tmp_path, monkeypatch):
    import app as app_module
    from config import get_config
    from services.x_client import CircuitBreaker
    from services.crisis import CrisisService
    from datetime import datetime, timedelta
    from types import SimpleNamespace
    ledger = DecisionLedger(path=str(tmp_path / "read.jsonl"))
    ledger.record("boot", {})
    before = ledger.replay()
    breaker = CircuitBreaker(failure_count=5, last_failure_time=datetime.now()-timedelta(hours=1))
    set_shared_instances(ledger=ledger)
    monkeypatch.setattr(app_module.runner, "crisis_service", CrisisService())
    monkeypatch.setattr(app_module.runner, "x_client", SimpleNamespace(circuit_breakers={"write": breaker}))
    live_before = get_config().LIVE
    try:
        await app_module.health_check()
        result = await app_module.health_safety()
        assert result["safe_to_operate"] is True
        assert breaker.failure_count == 5
        assert ledger.replay() == before and get_config().LIVE is live_before
    finally:
        reset_shared_instances()


def test_authenticated_non_admin_denied_at_http_layer(monkeypatch):
    import jwt
    import app as app_module
    from config import get_config
    from fastapi.testclient import TestClient
    from datetime import datetime, UTC, timedelta
    config = get_config()
    claims = {"sub": "test-reader", "roles": ["user"],
              "exp": datetime.now(UTC)+timedelta(minutes=1)}
    if config.JWT_ISSUER:
        claims["iss"] = config.JWT_ISSUER
    if config.JWT_AUDIENCE:
        claims["aud"] = config.JWT_AUDIENCE
    token = jwt.encode(claims, config.JWT_SECRET, algorithm="HS256")
    response = TestClient(app_module.app).get("/api/health/safety", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403


@pytest.mark.parametrize("empty", [False, True])
async def test_missing_or_empty_ledger_is_unknown_without_mutation(tmp_path, monkeypatch, empty):
    import app as app_module
    from services.crisis import CrisisService
    path = tmp_path / "absent.jsonl"
    if empty:
        path.write_text("")
    ledger = DecisionLedger(str(path))
    set_shared_instances(ledger=ledger)
    monkeypatch.setattr(app_module.runner, "crisis_service", CrisisService())
    try:
        response = await app_module.health_safety()
        assert response["safe_to_operate"] is None
        assert response["ledger_ok"] is None
        assert path.exists() is empty
        if empty:
            assert path.read_text() == ""
    finally:
        reset_shared_instances()


async def test_whitespace_is_not_a_verified_history(tmp_path, monkeypatch):
    import app as app_module
    from services.crisis import CrisisService
    path = tmp_path / "blank.jsonl"
    path.write_text(" \n")
    set_shared_instances(ledger=DecisionLedger(str(path)))
    monkeypatch.setattr(app_module.runner, "crisis_service", CrisisService())
    try:
        assert (await app_module.health_safety())["safe_to_operate"] is None
        assert path.read_text() == " \n"
    finally:
        reset_shared_instances()
