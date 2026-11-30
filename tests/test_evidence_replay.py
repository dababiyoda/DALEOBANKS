"""Fresh retry keys and historical duplicate rows cannot invent sample size."""
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from db.models import OpportunityPacket, ValidationResult
from db.session import get_db_session, init_db
from services.decision_episode import build_episode
from services.evidence_policy import evaluate_work, evidence_quality_multiplier, evidence_window, evidence_weighted_j, institutional_metrics, learning_reward
from services.ledger import DecisionLedger, reset_shared_instances, set_shared_instances
from services.raw_vault import RawVault, set_raw_vault
from services.selector import Selector
from services.validation_results import attest_result_intake, record_result, result_hash, ResultIntakeError
from tests.evidence_helpers import external_provenance, operator_context


class Persona:
    def get_current_persona(self):
        return {"content_mix": {}}


@pytest.fixture
def state(tmp_path):
    init_db()
    ledger = DecisionLedger(str(tmp_path / "ledger.jsonl"))
    ledger.record("boot", {"mode": "offline-test"})
    set_shared_instances(ledger=ledger)
    set_raw_vault(RawVault(str(tmp_path / "raw.jsonl")))
    with get_db_session() as session:
        packet = OpportunityPacket(core_thesis="one offline observation")
        session.add(packet)
        session.commit()
    end = datetime.now(UTC) - timedelta(seconds=1)
    data = {
        "opportunity_packet_id": packet.id,
        "observation_window_start": (end-timedelta(hours=72)).isoformat(),
        "observation_window_end": end.isoformat(),
        "evidence_tier": "conversation", "evidence_quality": 1., "result_classification": "success",
        "measured_outcomes": {"replies": 3}, "raw_evidence_refs": ["test:one-capture"],
        "metadata": external_provenance(learning_arm="POST_PROPOSAL"),
    }
    yield ledger, packet, data
    reset_shared_instances()
    set_raw_vault(None)


def admit(session, ledger, data, key):
    receipt = attest_result_intake(data, context=operator_context(), ledger=ledger)
    return record_result(session, {**data, "idempotency_key": key}, operator="offline-test-operator",
                         ledger=ledger, operator_attestation_receipt=receipt)


def historical_copy(session, ledger, original, **changes):
    """Represent a duplicate written by the earlier intake implementation."""
    duplicate = replace(original, id=str(uuid4()), idempotency_key=str(uuid4()), **changes)
    duplicate.record_hash = result_hash(duplicate)
    ledger.record("validation_result_recorded", {
        "id": duplicate.id, "opportunity_packet_id": duplicate.opportunity_packet_id,
        "record_hash": duplicate.record_hash, "intake_hash": duplicate.intake_hash,
        "result_classification": duplicate.result_classification,
    })
    session.add(duplicate)
    session.commit()
    return duplicate


def test_new_keys_replay_one_result_and_one_learning_update(state):
    ledger, _, data = state
    selector = Selector(Persona())
    with get_db_session() as session:
        results = [admit(session, ledger, data, key) for key in ("a", "b", "c")]
        assert len({record.id for record, _ in results}) == 1
        assert [duplicate for _, duplicate in results] == [False, True, True]
        for result, _ in results:
            selector.record_outcome({"validation_result_id": result.id, "goal_j_without_fame": 1.},
                                    arm="POST_PROPOSAL")
        assert session.query(ValidationResult).count() == 1
        assert evidence_window(session, ledger)["qualifying_evidence_count"] == 1
    assert len(ledger.replay("learning_result_applied")) == 1
    assert selector.bandit.state()["POST_PROPOSAL"].pulls == 1


def test_collapsed_key_remains_bound_to_original_payload_after_restart(state, tmp_path, monkeypatch):
    ledger, _, data = state
    monkeypatch.setenv("PERSIST_STORE", "true")
    monkeypatch.setenv("DB_SNAPSHOT_PATH", str(tmp_path / "snapshot.jsonl"))
    with get_db_session() as session:
        first, _ = admit(session, ledger, data, "first")
        duplicate, _ = admit(session, ledger, data, "retry")
        assert duplicate.id == first.id
    init_db()
    restarted = DecisionLedger(ledger.path)
    changed = deepcopy(data)
    changed["measured_outcomes"] = {"replies": 99}
    with get_db_session() as session:
        with pytest.raises(ResultIntakeError) as conflict:
            record_result(session, {**changed, "idempotency_key": "retry"}, operator="offline-test-operator",
                          ledger=restarted)
        assert conflict.value.status_code == 409
        repeated, replayed = admit(session, restarted, data, "retry")
        assert replayed and repeated.id == first.id


def test_service_observation_may_receive_one_later_human_review(state):
    ledger, _, data = state
    with get_db_session() as session:
        unverified, _ = record_result(session, {**data, "idempotency_key": "service"},
                                     operator="evidence-service", ledger=ledger)
        reviewed, _ = admit(session, ledger, data, "review")
        repeated, duplicate = admit(session, ledger, data, "another-review-key")
        assert duplicate and reviewed.id == repeated.id != unverified.id
        assert unverified.provenance_status == "unverified"
        metrics = institutional_metrics(session, ledger)
        assert metrics["records_total"] == 2
        assert metrics["qualified_records_total"] == 1
        assert metrics["unique_external_intakes_total"] == 1
        assert metrics["unverified_results_retained"] == 1


def test_historical_duplicates_are_preserved_but_do_not_weight_metrics(state):
    ledger, packet, data = state
    with get_db_session() as session:
        original, _ = admit(session, ledger, data, "original")
        historical_copy(session, ledger, original)
        historical_copy(session, ledger, original)
        different = deepcopy(data)
        different.update(evidence_tier="observation", raw_evidence_refs=["test:distinct-capture"])
        admit(session, ledger, different, "distinct")
        metrics = institutional_metrics(session, ledger)
        assert metrics["records_total"] == metrics["qualified_records_total"] == 4
        assert metrics["unique_external_intakes_total"] == 2
        assert metrics["duplicate_external_records_retained"] == 2
        assert metrics["validation_results_total"] == 2
        assert metrics["evidence_tier_distribution"] == {"conversation": 1, "observation": 1}
        assert evidence_quality_multiplier(session, ledger) == .4
        assert len(build_episode(session, packet.id, ledger=ledger)["validation_result"]) == 4


@pytest.mark.parametrize("legacy_receipt", [False, True])
def test_historical_result_ids_cannot_repeat_learning_or_restore_duplicate_trials(state, legacy_receipt):
    ledger, _, data = state
    with get_db_session() as session:
        original, _ = admit(session, ledger, data, "original")
        duplicate = historical_copy(session, ledger, original)
    if legacy_receipt:
        ledger.record("learning_result_applied", {"result_id": original.id, "arm": "POST_PROPOSAL", "reward": .6})
    selector = Selector(Persona())
    for result in (original, duplicate):
        selector.record_outcome({"validation_result_id": result.id, "goal_j_without_fame": 1.}, arm="POST_PROPOSAL")
    assert selector.bandit.state()["POST_PROPOSAL"].pulls == 1
    assert len(ledger.replay("learning_result_applied")) == 1
    ledger.record("learning_result_applied", {"result_id": duplicate.id, "arm": "POST_PROPOSAL", "reward": .6})
    restored = Selector(Persona())
    assert restored.bandit.state()["POST_PROPOSAL"].pulls == 1


def test_newer_historical_duplicate_cannot_refresh_an_expired_evidence_window(state):
    ledger, _, data = state
    old_end = datetime.now(UTC)-timedelta(days=40)
    data.update(observation_window_start=(old_end-timedelta(hours=72)).isoformat(),
                observation_window_end=old_end.isoformat())
    with get_db_session() as session:
        original, _ = admit(session, ledger, data, "original")
        historical_copy(session, ledger, original, created_at=old_end+timedelta(days=1))
        metrics = institutional_metrics(session, ledger)
        assert metrics["qualified_records_total"] == 2
        assert metrics["unique_external_intakes_total"] == 1
        assert metrics["evidence_window"]["empty"]
        assert metrics["validation_results_total"] == 0


def test_first_submission_of_stale_observation_remains_historical_without_current_promotion(state):
    ledger, packet, data = state
    old_end = datetime.now(UTC)-timedelta(days=730)
    data.update(observation_window_start=(old_end-timedelta(hours=72)).isoformat(),
                observation_window_end=old_end.isoformat())
    with get_db_session() as session:
        result, duplicate = admit(session, ledger, data, "first-historical-submission")
        assert not duplicate and result.created_at > datetime.now(UTC)-timedelta(minutes=1)
        assert evidence_window(session, ledger)["empty"]
        assert evidence_quality_multiplier(session, ledger) == 0
        assert evidence_weighted_j(100, session, ledger)["evidence_weighted_j"] == 0
        assert not evaluate_work(session, "internal_expansion", ledger=ledger)["allowed"]
        assert not learning_reward(session, base_j=1, result_id=result.id, arm="POST_PROPOSAL", ledger=ledger)["observed"]
        episode = build_episode(session, packet.id, ledger=ledger)
        assert episode["loop_closed"] and episode["externally_closed"]
        assert episode["validation_result"][0]["id"] == result.id
        metrics = institutional_metrics(session, ledger)
        assert metrics["records_total"] == metrics["qualified_records_total"] == 1
        assert metrics["validation_results_total"] == 0
