"""Adversarial checks of real proposal, promotion and failure boundaries."""
import ast
from pathlib import Path

import pytest

from db.models import ExperimentProposal, GoalProposal, Tweet, ValidationResult
from db.session import get_db_session, init_db
from evidence_helpers import attested_result
from services.digest import DigestService
from services.evidence_policy import (
    constitutional_health, evaluate_work, evidence_quality_multiplier,
    evidence_weighted_j, institutional_metrics, learning_reward,
)
from services.experiments import ExperimentsService
from services.ledger import DecisionLedger, set_shared_instances, reset_shared_instances
from services.planner import PlannerService
from services.selector import Selector


@pytest.fixture
def state(tmp_path):
    init_db()
    ledger = DecisionLedger(path=str(tmp_path / "ledger.jsonl"))
    ledger.record("boot", {"mode": "offline-test"})
    set_shared_instances(ledger=ledger)
    yield ledger
    reset_shared_instances()


class Persona:
    def get_current_persona(self):
        return {"content_mix": {}}


def test_popularity_and_approval_cannot_bypass_expansion_gate(state):
    service = DigestService(ledger=state)
    experiments = ExperimentsService()
    planner = PlannerService(ledger=state)
    with get_db_session() as session:
        for i in range(4):
            session.add(Tweet(id=str(i), text="a generated claim", kind="post", topic="newtopic", j_score=1e9))
        session.add(ExperimentProposal(dimension="topic", value="newtopic", status="approved"))
        session.add(GoalProposal(proposal={"objective": "grow forever"}, status="approved"))
        session.commit()
        assert service.propose_experiments(session, experiments) == []
        assert service.apply_approved_experiments(session, experiments) == 0
        planner._file_goal_proposal(session, {"objective": "more machinery"}, "internal consensus")
        assert session.query(GoalProposal).count() == 1
        assert planner.get_active_okr(session) == planner.default_okr
        assert "newtopic" not in experiments.arms["topic"]
    assert len(state.replay("anti_cathedral_decision")) >= 4
    assert all(not e["payload"]["allowed"] for e in state.replay("anti_cathedral_decision"))


async def test_weekly_scheduler_admits_only_policy_permitted_work(state, monkeypatch):
    planner = PlannerService(ledger=state)
    async def analysis(_):
        return {}
    async def strategy(*_):
        return {}
    async def tasks(*_):
        return [
            {"task": "prepare a bounded observation", "work_category": "external_evidence_producing"},
            {"task": "repair verified defect", "work_category": "critical_reliability_repair"},
            {"task": "another dashboard", "work_category": "internal_expansion"},
            {"task": "unclassified automatic work", "work_category": "unknown"},
        ]
    monkeypatch.setattr(planner, "_analyze_recent_performance", analysis)
    monkeypatch.setattr(planner, "_generate_strategic_plan", strategy)
    monkeypatch.setattr(planner, "_generate_tactical_tasks", tasks)
    monkeypatch.setattr(planner, "_update_okrs", strategy)
    with get_db_session() as session:
        plan = await planner.create_weekly_plan(session)
    assert len(plan["tactical_tasks"]) == 2 and len(plan["blocked_tasks"]) == 2
    assert all(t["external_action_authorized"] is False for t in plan["tactical_tasks"])


def test_unknown_ledger_zeroes_scores_and_denies_expansion(state, monkeypatch):
    with get_db_session() as session:
        attested_result(session, ledger=state, tier="payment", quality=1.0)
        def unreadable():
            raise OSError("unreadable")
        monkeypatch.setattr(state, "verify_chain", unreadable)
        health = constitutional_health(state)
        assert health["healthy"] is None and health["gate"] == 0.0
        assert evidence_weighted_j(1e20, session, state)["evidence_weighted_j"] == 0
        assert not evaluate_work(session, "internal_expansion", ledger=state)["allowed"]


def test_unledgered_policy_cannot_admit_work(state, monkeypatch):
    def failure(*args, **kwargs):
        raise OSError("full disk")
    monkeypatch.setattr(state, "record", failure)
    with get_db_session() as session:
        decision = evaluate_work(session, "security_repair", ledger=state)
    assert decision["allowed"] is False
    assert "unavailable" in decision["reason"]


def test_raw_scores_do_not_promote_strategy_and_observations_cannot_replay(state):
    selector = Selector(Persona())
    selector.record_outcome({"j_score": 1e9, "qualified_reward": 1}, arm="POST_PROPOSAL")
    assert selector.bandit.state()["POST_PROPOSAL"].pulls == 0
    with get_db_session() as session:
        result = attested_result(session, ledger=state, tier="payment", quality=1,
                                 metadata={"learning_arm": "POST_PROPOSAL"})
    metrics = {"qualified_reward": 1, "validation_result_id": result.id}
    selector.record_outcome(metrics, arm="REPLY_MENTIONS")
    assert selector.bandit.state()["REPLY_MENTIONS"].pulls == 0
    selector.record_outcome(metrics, arm="POST_PROPOSAL")
    selector.record_outcome(metrics, arm="POST_PROPOSAL")
    assert selector.bandit.state()["POST_PROPOSAL"].pulls == 1
    assert len(state.replay("learning_result_applied")) == 1


def test_negative_evidence_closes_loop_but_is_not_positive_reward(state):
    with get_db_session() as session:
        negative = attested_result(session, ledger=state, classification="negative",
                                   metadata={"learning_arm": "POST_PROPOSAL"})
        reward = learning_reward(session, base_j=1, result_id=negative.id, arm="POST_PROPOSAL", ledger=state)
        metrics = institutional_metrics(session, ledger=state, base_j=0)
        assert metrics["closed"] == 1 and metrics["negative_retention_rate"] == 1.0
        assert reward["observed"] and reward["reward"] == 0
        assert metrics["result_classification_distribution"] == {"negative": 1}
        session.delete(negative)
        session.commit()
        after = institutional_metrics(session, ledger=state)
        assert after["negative_retention_rate"] == 0
        assert after["missing_negative_result_ids"] == [negative.id]


def test_unknown_tier_or_internal_prose_cannot_be_evidence(state):
    with get_db_session() as session:
        session.add(ValidationResult(evidence_tier="payment", evidence_quality=1,
                                     measured_outcomes={"model_agreement": 10}))
        session.commit()
        assert evidence_quality_multiplier(session, state) == 0
        observed = attested_result(session, ledger=state)
        observed.evidence_tier = "unknown_tier"
        assert evidence_quality_multiplier(session, state) == 0


def test_even_decision_latency_uses_real_median(state):
    from db.models import ApprovalRequest
    from datetime import UTC, datetime, timedelta
    now = datetime.now(UTC)
    with get_db_session() as session:
        for seconds in (10, 30):
            session.add(ApprovalRequest(created_at=now-timedelta(seconds=seconds), decided_at=now,
                                        status="approved", decided_via="dashboard"))
        assert institutional_metrics(session, state)["median_approval_latency_seconds"] == 20


@pytest.mark.parametrize("path,function,guard", [
    ("services/digest.py", "propose_experiments", "evaluate_work"),
    ("services/digest.py", "apply_approved_experiments", "evaluate_work"),
    ("services/planner.py", "create_weekly_plan", "evaluate_work"),
    ("services/planner.py", "_file_goal_proposal", "evaluate_work"),
    ("services/planner.py", "get_active_okr", "evaluate_work"),
    ("services/perception.py", "apply_approved_discoveries", "evaluate_work"),
    ("services/selector.py", "record_outcome", "learning_reward"),
    ("services/experiments.py", "update_arm_rewards", "learning_reward"),
    ("services/experiments.py", "get_arm_performance", "learning_reward"),
])
def test_known_high_risk_promotion_paths_cannot_drop_policy_guard(path, function, guard):
    tree = ast.parse(Path(path).read_text())
    node = next(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == function)
    assert any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == guard for n in ast.walk(node))


def test_learning_posterior_reconstructs_from_canonical_results(state):
    first = Selector(Persona())
    with get_db_session() as session:
        result = attested_result(session, ledger=state, tier="payment", quality=1,
                                 metadata={"learning_arm": "POST_PROPOSAL"})
    first.record_outcome({"qualified_reward": 0.8, "validation_result_id": result.id}, arm="POST_PROPOSAL")
    before = first.bandit.state()["POST_PROPOSAL"]
    restored = Selector(Persona()).bandit.state()["POST_PROPOSAL"]
    assert (restored.alpha, restored.beta, restored.pulls) == (before.alpha, before.beta, before.pulls)
    assert len(state.replay("learning_result_applied")) == 1


async def test_result_intake_closes_learning_without_external_followup(state, monkeypatch):
    import app as app_module
    import runner
    from services.validation_results import record_result
    from datetime import UTC, datetime, timedelta
    from db.models import OpportunityPacket
    from tests.evidence_helpers import external_provenance, operator_context
    selector = Selector(Persona())
    monkeypatch.setattr(runner, "selector", selector)
    with get_db_session() as session:
        packet = OpportunityPacket(source="test", core_thesis="offline test")
        session.add(packet)
        session.commit()
    end = datetime.now(UTC)-timedelta(seconds=1)
    response = await app_module.record_validation_result(app_module.ValidationResultRequest(
        opportunity_packet_id=packet.id,
        attest_external_evidence=True,
        observation_window_start=(end-timedelta(hours=72)).isoformat(),
        observation_window_end=end.isoformat(),
        evidence_tier="observation", evidence_quality=0.8,
        result_classification="negative", measured_outcomes={"replies": 0},
        raw_evidence_refs=["test:zero-response"], metadata=external_provenance(learning_arm="POST_PROPOSAL"),
    ), context=operator_context())
    assert response["success"]
    state_now = selector.bandit.state()["POST_PROPOSAL"]
    assert state_now.pulls == 1 and state_now.alpha == 2
    assert not any(e["event"].startswith("publish") or e["event"] == "capability_consumed" for e in state.entries())


def test_internal_reflection_is_retained_without_becoming_verified_memory(state):
    from db.models import Action, Note
    from services.reflection import ReflectionService
    service = ReflectionService(ledger=state)
    with get_db_session() as session:
        service.generate_reflection(session)
        assert session.query(Note).count() == 0
        records = session.query(Action).filter(lambda a: a.kind == "reflection_hypothesis").all()
        assert len(records) == 1
        assert records[0].meta_json["evidence_status"] == "unverified_hypothesis"
    assert len(state.replay("reflection_hypothesis")) == 1
    assert state.replay("reflection_lesson") == []


def test_reflection_cannot_enter_memory_when_receipt_write_fails(state, monkeypatch):
    from db.models import Action, Note
    from services.reflection import ReflectionService
    service = ReflectionService(ledger=state)
    def unavailable(*_):
        raise OSError("ledger unavailable")
    monkeypatch.setattr(state, "record", unavailable)
    with get_db_session() as session:
        service.generate_reflection(session)
        assert session.query(Note).count() == 0
        assert session.query(Action).count() == 0
