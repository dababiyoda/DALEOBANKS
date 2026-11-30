"""A service/admin JWT must never bypass signed response verification via push."""
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient

from config import get_config
from db.models import ApprovalRequest, OpportunityPacket, VentureAssessment
from db.session import get_db_session, init_db
from services.ledger import DecisionLedger, reset_shared_instances, set_shared_instances
from tests.bridge_fixtures import assessment_wire

PATH = "/api/wealthmachine/assessments/receive"


def _headers(monkeypatch, role):
    config = get_config()
    monkeypatch.setattr(config, "JWT_SECRET", "synthetic-callback-test-secret-never-a-real-key")
    monkeypatch.setattr(config, "JWT_AUDIENCE", "synthetic-callback-audience")
    monkeypatch.setattr(config, "JWT_ISSUER", "synthetic-callback-issuer")
    token = jwt.encode({"sub": "synthetic-reviewer", "roles": [role],
        "exp": datetime.now(UTC) + timedelta(minutes=1),
        "aud": config.JWT_AUDIENCE, "iss": config.JWT_ISSUER},
        config.JWT_SECRET, algorithm="HS256")
    return {"Authorization": "Bearer " + token}


def _snapshot():
    with get_db_session() as session:
        return {model.__name__: [asdict(row) for row in session.query(model).all()]
                for model in (OpportunityPacket, VentureAssessment, ApprovalRequest)}


@pytest.mark.parametrize("role", ["service", "admin"])
def test_authenticated_unsigned_push_never_intakes_or_prepares_actions(tmp_path, monkeypatch, role):
    import app as app_module
    init_db()
    packet = OpportunityPacket(status="approved")
    with get_db_session() as session:
        session.add(packet)
        session.commit()
    before = _snapshot()
    ledger = DecisionLedger(path=str(tmp_path / "ledger.jsonl"))
    set_shared_instances(ledger=ledger)

    def forbidden(*args, **kwargs):
        raise AssertionError("Retired callback must not access intake or notifications")

    monkeypatch.setattr(app_module, "get_db_session", forbidden)
    monkeypatch.setattr(app_module, "get_wealthmachine_client", forbidden)
    monkeypatch.setattr(app_module, "get_operator_line", forbidden)
    try:
        client = TestClient(app_module.app)
        headers = _headers(monkeypatch, role)
        for _ in range(2):
            response = client.post(PATH, json=assessment_wire(packet), headers=headers)
            assert response.status_code == 410
            assert response.json()["detail"]["code"] == "assessment_push_disabled"
        assert _snapshot() == before
        receipts = ledger.replay("bridge_callback_rejected")
        assert len(receipts) == 2
        assert all(receipt["payload"] == {
            "route": PATH, "reason": "unsupported_push_transport"} for receipt in receipts)
        assert not ledger.replay("venture_assessment")
        assert get_config().LIVE is False
    finally:
        reset_shared_instances()


def test_disabled_callback_still_requires_authenticated_role(monkeypatch):
    import app as app_module
    client = TestClient(app_module.app)
    assert client.post(PATH, json={}).status_code in (401, 403)
    assert client.post(PATH, json={}, headers=_headers(monkeypatch, "user")).status_code == 403


def test_callback_receipt_failure_still_cannot_admit_payload(tmp_path, monkeypatch):
    import app as app_module
    ledger = DecisionLedger(path=str(tmp_path / "ledger.jsonl"))
    set_shared_instances(ledger=ledger)
    def unavailable(*args, **kwargs):
        raise OSError("synthetic ledger unavailable")
    monkeypatch.setattr(ledger, "record", unavailable)
    try:
        response = TestClient(app_module.app).post(PATH, json={},
            headers=_headers(monkeypatch, "service"))
        assert response.status_code == 503
        assert response.json()["detail"] == "Rejection receipt unavailable"
    finally:
        reset_shared_instances()
