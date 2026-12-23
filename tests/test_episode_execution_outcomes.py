"""Transport uncertainty remains visible in the read-only decision corpus."""
from dataclasses import asdict

import pytest

from db.models import CapabilityGrant, MediaAssetDraft, OpportunityPacket
from db.session import get_db_session, init_db
from services.decision_episode import build_episode
from services.ledger import DecisionLedger


@pytest.fixture
def episode_state(tmp_path):
    init_db()
    ledger = DecisionLedger(str(tmp_path / "ledger.jsonl"))
    with get_db_session() as session:
        packet = OpportunityPacket(core_thesis="offline synthetic execution reconstruction")
        draft = MediaAssetDraft(source_opportunity_packet_id=packet.id)
        grant = CapabilityGrant(resource=draft.id)
        for record in (packet, draft, grant):
            session.add(record)
        session.commit()
    return ledger, packet, draft, grant


def prepared(ledger, grant, execution_id="attempt-1"):
    return ledger.record("external_execution_prepared", {
        "execution_id": execution_id, "capability_grant_id": grant.id,
        "platform": "x", "resource": grant.resource,
        "account_lane_id": "offline-test-lane", "target": "offline-test-account",
    })


def outcome(ledger, grant, status, execution_id="attempt-1"):
    return ledger.record("external_execution_result", {
        "execution_id": execution_id, "capability_grant_id": grant.id,
        "outcome": status, "reason": "offline test", "result_ref": "test:receipt",
    })


@pytest.mark.parametrize("status", ["succeeded", "definitely_not_executed", "unknown"])
def test_transport_results_reconstruct_via_grant_reference(episode_state, status):
    ledger, packet, draft, grant = episode_state
    prepared(ledger, grant)
    outcome(ledger, grant, status)
    before = ledger.entries()
    with get_db_session() as session:
        source_before = (asdict(packet), asdict(draft), asdict(grant))
        episode = build_episode(session, packet.id, ledger=ledger)
        assert (asdict(packet), asdict(draft), asdict(grant)) == source_before
    assert ledger.entries() == before
    assert episode["execution_state"] == status
    assert episode["execution_outcome_unresolved"] is (status == "unknown")
    assert episode["execution_attempts"][0]["execution_id"] == "attempt-1"
    assert len(episode["execution_receipts"]) == 2
    assert len(episode["executed_action"]) == 1
    assert not episode["externally_closed"]  # execution is never fabricated audience evidence


def test_prepared_execution_without_outcome_is_explicitly_missing(episode_state):
    ledger, packet, _, grant = episode_state
    prepared(ledger, grant)
    with get_db_session() as session:
        episode = build_episode(session, packet.id, ledger=ledger)
    assert episode["execution_state"] == "missing"
    assert episode["unresolved_execution_ids"] == ["attempt-1"]
    assert "executed_action" in episode["missing_stages"]
    assert episode["executed_action"] is None


def test_outer_dry_run_never_erases_unknown_external_result(episode_state):
    ledger, packet, draft, grant = episode_state
    prepared(ledger, grant)
    outcome(ledger, grant, "unknown")
    ledger.record("publish_result", {"draft_id": draft.id, "dry_run": True})
    ledger.record("executed_draft_publish", {"draft_id": draft.id, "dry_run": True})
    with get_db_session() as session:
        episode = build_episode(session, packet.id, ledger=ledger)
    assert len(episode["executed_action"]) == 3
    assert episode["execution_state"] == "unknown"
    assert episode["execution_outcome_unresolved"]
    assert episode["unresolved_execution_ids"] == ["attempt-1"]


def test_conflicting_result_receipts_fail_toward_unknown(episode_state):
    ledger, packet, _, grant = episode_state
    prepared(ledger, grant)
    outcome(ledger, grant, "succeeded")
    outcome(ledger, grant, "definitely_not_executed")
    with get_db_session() as session:
        episode = build_episode(session, packet.id, ledger=ledger)
    assert episode["execution_state"] == "unknown"
    assert episode["execution_attempts"][0]["reported_outcomes"] == ["succeeded", "definitely_not_executed"]


def test_unknown_receipt_without_execution_id_is_still_visible(episode_state):
    ledger, packet, _, grant = episode_state
    receipt = ledger.record("external_execution_result", {"capability_grant_id": grant.id, "outcome": "unknown"})
    with get_db_session() as session:
        episode = build_episode(session, packet.id, ledger=ledger)
    assert episode["execution_state"] == "unknown"
    assert episode["unresolved_execution_ids"] == ["receipt:" + receipt["hash"]]


def test_legacy_execution_remains_visible_without_inventing_last_mile_certainty(episode_state):
    ledger, packet, draft, _ = episode_state
    ledger.record("executed_draft_publish", {"draft_id": draft.id, "dry_run": True})
    with get_db_session() as session:
        episode = build_episode(session, packet.id, ledger=ledger)
    assert episode["executed_action"]
    assert episode["execution_state"] == "legacy_unclassified"
    assert episode["execution_outcome_unresolved"]


def test_unverified_ledger_cannot_report_a_resolved_execution(episode_state, monkeypatch):
    ledger, packet, _, grant = episode_state
    prepared(ledger, grant)
    outcome(ledger, grant, "succeeded")
    monkeypatch.setattr(ledger, "verify_chain", lambda: (False, 1))
    with get_db_session() as session:
        episode = build_episode(session, packet.id, ledger=ledger)
    assert episode["execution_state"] == "unverifiable"
    assert episode["execution_outcome_unresolved"]
    assert not episode["execution_receipts_verified"]
    assert episode["execution_receipts"]  # preserve the conflicting record for review
