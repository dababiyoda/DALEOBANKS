"""Human review and contradictory provenance cannot be replaced by metadata."""
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest

from config import get_config
from db.models import OpportunityPacket, ValidationResult
from db.session import get_db_session, init_db
from services.decision_episode import build_episode
from services.evidence_policy import evaluate_work, evidence_quality_multiplier, evidence_weighted_j, learning_reward
from services.ledger import DecisionLedger, reset_shared_instances, set_shared_instances
from services.raw_vault import RawVault, set_raw_vault
from services.validation_results import attest_result_intake, qualifies_as_external, record_result, ResultIntakeError
from tests.evidence_helpers import external_provenance, operator_context


@pytest.fixture
def state(tmp_path):
    init_db()
    ledger = DecisionLedger(str(tmp_path / "ledger.jsonl"))
    ledger.record("boot", {"mode": "offline-test"})
    set_shared_instances(ledger=ledger)
    set_raw_vault(RawVault(str(tmp_path / "raw.jsonl")))
    with get_db_session() as session:
        packet = OpportunityPacket(source="offline-audit", core_thesis="synthetic test observation")
        session.add(packet)
        session.commit()
    yield ledger, packet
    reset_shared_instances()
    set_raw_vault(None)


def data_for(packet, tier="conversation"):
    end = datetime.now(UTC) - timedelta(seconds=1)
    data = {
        "opportunity_packet_id": packet.id,
        "observation_window_start": (end - timedelta(hours=72)).isoformat(),
        "observation_window_end": end.isoformat(),
        "evidence_tier": tier, "evidence_quality": 1.0,
        "result_classification": "success", "raw_evidence_refs": ["test:capture"],
        "measured_outcomes": {"substantive_replies": 3}, "metadata": external_provenance(),
    }
    if tier == "payment":
        data["measured_outcomes"] = {"paid_count": 1, "revenue_amount": 10.0, "currency": "USD"}
        data["metadata"]["payment_verification"] = {
            "status": "settled", "method": "operator_transaction_review",
            "verified_by": "offline-test-operator", "amount": 10.0, "count": 1,
            "currency": "USD", "receipt_refs": ["test:capture"],
        }
    return data


def recorded(session, ledger, data, *, attest=True, operator="offline-test-operator", receipt=""):
    if attest:
        receipt = attest_result_intake(data, context=operator_context(), ledger=ledger)
    return record_result(session, data, operator=operator, ledger=ledger,
                         operator_attestation_receipt=receipt)[0]


@pytest.mark.parametrize("tier,weight", [("observation", .2), ("engagement", .4),
                                        ("conversation", .6), ("commitment", .8), ("payment", 1.)])
def test_each_evidence_tier_requires_explicit_human_review(state, tier, weight):
    ledger, packet = state
    with get_db_session() as session:
        result = recorded(session, ledger, data_for(packet, tier))
        assert qualifies_as_external(result, ledger)
        assert evidence_quality_multiplier(session, ledger) == weight
        assert evidence_weighted_j(100, session, ledger)["evidence_weighted_j"] == weight * 100
    assert len(ledger.replay("operator_evidence_attested")) == 1
    assert result.operator_attestation_receipt


@pytest.mark.parametrize("changes", [
    {"evidence_origin": "model"}, {"evidence_origin": "internal"}, {"evidence_origin": "synthetic"},
    {"evidence_origin": "unverified"}, {"external": False}, {"external": "true"},
    {"evidence_verified": False}, {"evidence_status": "unverified"}, {"source": "model-generated"},
    {"mode": "synthetic"}, {"self_authored": True}, {"provenance": {"origin": "internal"}},
    {"provenance": {"external": False}}, {"evidence_attestation": {"verified": False}},
])
def test_contradictory_provenance_is_preserved_without_promotion(state, changes):
    ledger, packet = state
    data = data_for(packet)
    data["metadata"].update(changes)
    with get_db_session() as session:
        result = recorded(session, ledger, data)
        assert session.query(ValidationResult).count() == 1
        assert result.raw_vault_id and result.record_hash
        assert not qualifies_as_external(result, ledger)
        assert evidence_weighted_j(100, session, ledger)["evidence_weighted_j"] == 0
        assert not evaluate_work(session, "internal_expansion", ledger=ledger)["allowed"]
        episode = build_episode(session, packet.id, ledger=ledger)
        assert episode["loop_closed"]  # the submitted outcome remains reconstructable
        assert not episode["externally_closed"]
        assert episode["validation_result"][0]["id"] == result.id


@pytest.mark.parametrize("missing", ["mode", "evidence_origin", "external", "evidence_verified"])
def test_missing_provenance_never_infers_externality(state, missing):
    ledger, packet = state
    data = data_for(packet)
    del data["metadata"][missing]
    with get_db_session() as session:
        result = recorded(session, ledger, data)
        assert not qualifies_as_external(result, ledger)


@pytest.mark.parametrize("section,key,value", [
    ("outcomes", "paid_count", 0), ("outcomes", "paid_count", True),
    ("outcomes", "revenue_amount", 0), ("outcomes", "revenue_amount", -5),
    ("outcomes", "revenue_amount", "10"), ("outcomes", "currency", "usd"),
    ("review", "amount", 20), ("review", "count", 2), ("review", "count", True),
    ("review", "currency", "EUR"), ("review", "receipt_refs", []),
    ("review", "receipt_refs", ["unreferenced-receipt"]), ("review", "status", "promised"),
    ("review", "verified_by", "the-model"), ("review", "method", "model_consensus"),
    ("review", "verified", False), ("review", "external", False),
])
def test_payment_tier_does_not_certify_malformed_or_incoherent_claims(state, section, key, value):
    ledger, packet = state
    data = data_for(packet, "payment")
    target = data["measured_outcomes"] if section == "outcomes" else data["metadata"]["payment_verification"]
    target[key] = value
    with get_db_session() as session:
        result = recorded(session, ledger, data)
        assert result.evidence_tier == "payment"  # retain the claim, without accepting it
        assert not qualifies_as_external(result, ledger)
        assert evidence_quality_multiplier(session, ledger) == 0


def test_self_authored_claim_without_payment_review_cannot_receive_payment_weight(state):
    ledger, packet = state
    data = data_for(packet, "payment")
    del data["metadata"]["payment_verification"]
    data["raw_evidence_refs"] = ["model://self-authored-output"]
    data["measured_outcomes"] = {"model_confidence": .99}
    data["metadata"].update(evidence_origin="model", evidence_verified=False, external=False)
    with get_db_session() as session:
        result = recorded(session, ledger, data)
        assert not qualifies_as_external(result, ledger)
        assert evidence_weighted_j(100, session, ledger)["evidence_weighted_j"] == 0
        assert not evaluate_work(session, "internal_expansion", ledger=ledger)["allowed"]


def test_operator_string_or_unrelated_receipt_cannot_certify_service_result(state):
    ledger, packet = state
    data = data_for(packet)
    receipt = attest_result_intake(data, context=operator_context(), ledger=ledger)
    altered = deepcopy(data)
    altered["measured_outcomes"] = {"substantive_replies": 999}
    with get_db_session() as session:
        for payload, supplied in ((data, ""), (altered, receipt)):
            result = recorded(session, ledger, payload, attest=False, receipt=supplied)
            assert result.provenance_status == "unverified"
            assert not qualifies_as_external(result, ledger)


def test_service_context_cannot_write_operator_attestation(state):
    ledger, packet = state
    context = operator_context()
    context.roles = ["evidence_service"]
    with pytest.raises(ResultIntakeError, match="authenticated human"):
        attest_result_intake(data_for(packet), context=context, ledger=ledger)
    assert ledger.replay("operator_evidence_attested") == []


def test_negative_and_incomplete_outcomes_remain_visible_with_distinct_closure(state):
    ledger, packet = state
    data = data_for(packet, "observation")
    data.update(result_classification="negative", measured_outcomes={"replies": 0})
    with get_db_session() as session:
        result = recorded(session, ledger, data)
        episode = build_episode(session, packet.id, ledger=ledger)
        assert episode["loop_closed"] and episode["externally_closed"]
        assert "executed_action" in episode["missing_stages"]  # receipt was never invented
        reward = learning_reward(session, base_j=1, result_id=result.id, ledger=ledger)
        assert reward["observed"] and reward["reward"] == 0
        incomplete = deepcopy(data)
        incomplete.update(raw_evidence_refs=[], result_classification="inconclusive")
        unverified = recorded(session, ledger, incomplete)
        episode = build_episode(session, packet.id, ledger=ledger)
        assert unverified.id in episode["unverified_result_ids"]
        assert len(episode["validation_result"]) == 2


async def test_http_admin_attests_service_preserves_and_anonymous_is_refused(state, monkeypatch):
    import app as app_module
    from services.security import role_limiter
    ledger, packet = state
    config = get_config()
    monkeypatch.setattr(config, "ADMIN_TOKEN", "test-admin-secret-" * 4)
    monkeypatch.setattr(config, "JWT_SECRET", "test-signing-secret-" * 4)
    monkeypatch.setattr(config, "JWT_AUDIENCE", None)
    monkeypatch.setattr(config, "JWT_ISSUER", None)
    monkeypatch.setattr(config, "ALLOWED_IPS", [])
    role_limiter.history.clear()

    def headers(role):
        token = jwt.encode({"sub": "offline-test-operator" if role == "admin" else "test-evidence-service",
                            "roles": [role], "exp": datetime.now(UTC) + timedelta(minutes=5)},
                           config.JWT_SECRET, algorithm="HS256")
        return {"Authorization": "Bearer " + token}

    data = data_for(packet)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_module.app), base_url="http://test") as client:
        assert (await client.post("/api/validation-results", json=data)).status_code == 403
        denied = await client.post("/api/validation-results", json={**data, "attest_external_evidence": True},
                                   headers=headers("evidence_service"))
        assert denied.status_code == 403
        service = await client.post("/api/validation-results", json={**data, "idempotency_key": "service-observation"},
                                    headers=headers("evidence_service"))
        assert service.status_code == 200
        assert service.json()["provenance_status"] == "unverified"
        assert service.json()["qualifies_external"] is False
        admin = await client.post("/api/validation-results", json={**data, "idempotency_key": "human-reviewed-observation",
                                  "attest_external_evidence": True}, headers=headers("admin"))
        assert admin.status_code == 200
        assert admin.json()["provenance_status"] == "operator_attested"
        assert admin.json()["qualifies_external"] is True
    assert len(ledger.replay("operator_evidence_attested")) == 1
    with get_db_session() as session:
        assert session.query(ValidationResult).count() == 2
        assert sum(qualifies_as_external(result, ledger) for result in session.query(ValidationResult).all()) == 1


async def test_http_admin_result_does_not_implicitly_attest(state):
    import app as app_module
    ledger, packet = state
    response = await app_module.record_validation_result(
        app_module.ValidationResultRequest(**data_for(packet)), context=operator_context())
    assert response["success"] and response["qualifies_external"] is False
    assert ledger.replay("operator_evidence_attested") == []
