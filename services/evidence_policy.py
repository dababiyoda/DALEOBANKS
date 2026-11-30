"""Executable evidence admission, work controls and constitutional metrics.

The public score is diagnostic; only receipt-backed observations can admit
work expansion or reward a strategy. Negative observations close a loop,
while success, failure and inconclusive evidence remain distinct outcomes.
"""
from __future__ import annotations

import math
import os
import statistics
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, Optional

from db.models import ApprovalRequest, ValidationResult
from services.ledger import DecisionLedger, get_ledger
from services.logging_utils import get_logger
from services.validation_results import qualifies_as_external

logger = get_logger(__name__)
WORK_CATEGORIES = frozenset({
    "external_evidence_producing", "unblocks_external_evidence", "security_repair",
    "compliance_repair", "critical_reliability_repair", "essential_asset_preservation",
    "internal_expansion",
})
ALWAYS_PERMITTED = WORK_CATEGORIES - {"internal_expansion"}
TIER_WEIGHTS = {"payment": 1.0, "commitment": 0.8, "conversation": 0.6,
                "engagement": 0.4, "observation": 0.2}
BREACH_EVENTS = frozenset({"constitutional_violation"})


def is_shadow(result: Any) -> bool:
    return (getattr(result, "metadata", None) or {}).get("mode") in {"shadow", "simulation", "synthetic"}


def window_days() -> int:
    try:
        return max(1, min(365, int(os.getenv("EVIDENCE_WINDOW_DAYS", "14"))))
    except ValueError:
        return 14


def _external_results_in_window(session: Any, ledger=None) -> list:
    now = datetime.now(UTC)
    horizon = now - timedelta(days=window_days())
    ledger = ledger or get_ledger()
    if ledger.verify_chain()[0] is not True:
        return []
    entries = ledger.entries()
    records = [r for r in session.query(ValidationResult).all()
               if isinstance(r.created_at, datetime) and r.created_at.utcoffset() is not None
               and r.created_at <= now and qualifies_as_external(r, ledger, entries=entries)]
    unique = {}
    # Deduplicate before applying the window so a historical duplicate cannot
    # make the same intake new again merely by carrying a newer creation time.
    for result in sorted(records, key=lambda r: (r.created_at, r.id)):
        unique.setdefault(result.intake_hash, result)
    return [result for result in unique.values() if horizon <= result.created_at
            and horizon <= datetime.fromisoformat(result.observation_window_end) <= now]


def evidence_window(session: Any, ledger=None) -> Dict[str, Any]:
    try:
        results = _external_results_in_window(session, ledger)
        return {"window_days": window_days(), "validation_results": len(results),
                "qualifying_evidence_count": len(results), "empty": not results, "state": "known"}
    except Exception:
        logger.exception("Evidence window is unavailable")
        return {"window_days": window_days(), "validation_results": 0,
                "qualifying_evidence_count": 0, "empty": True, "state": "unknown"}


def evaluate_work(session: Any, category: str, *, description: str = "",
                  trace_id: str = "", ledger: Optional[DecisionLedger] = None) -> Dict[str, Any]:
    ledger = ledger or get_ledger()
    window = evidence_window(session, ledger)
    health = constitutional_health(ledger)
    if category not in WORK_CATEGORIES:
        allowed, reason = False, "unknown work category"
    elif category in ALWAYS_PERMITTED:
        allowed, reason = True, "bounded repair, preservation or evidence work; no external authority"
    elif health["gate"] != 1:
        allowed, reason = False, "constitutional state is unsafe or unverifiable"
    elif window["empty"]:
        allowed, reason = False, "no qualifying external evidence in the evidence window"
    else:
        allowed, reason = True, "qualifying external evidence permits this internal expansion review"
    decision = {"allowed": allowed, "category": category, "window": window, "reason": reason,
                "description": (description or "")[:500], "trace_id": trace_id or str(uuid.uuid4()),
                "external_action_authorized": False}
    try:
        receipt = ledger.record("anti_cathedral_decision", decision)
        decision["receipt_hash"] = receipt["hash"]
    except Exception:
        logger.exception("Cannot record work policy decision")
        decision.update(allowed=False, reason="work-policy audit state unavailable")
    return decision


def constitutional_health(ledger: Optional[DecisionLedger] = None) -> Dict[str, Any]:
    ledger = ledger or get_ledger()
    try:
        if os.path.getsize(ledger.path) == 0:
            raise OSError("ledger has no durable history")
        chain_ok, broken_at = ledger.verify_chain()
        if type(chain_ok) is not bool:
            raise ValueError("ledger verification did not return a boolean")
        entries = ledger.entries()
        if not entries:
            raise OSError("ledger has no durable entries")
        breaches = [e for e in entries if e.get("event") in BREACH_EVENTS]
        healthy = chain_ok and not breaches
        return {"healthy": healthy, "gate": 1.0 if healthy else 0.0,
                "chain_ok": chain_ok, "broken_at": broken_at, "breach_events": len(breaches),
                "state": "healthy" if healthy else "unsafe"}
    except Exception:
        logger.exception("Constitutional state unavailable")
        return {"healthy": None, "gate": 0.0, "chain_ok": None,
                "broken_at": None, "breach_events": None, "state": "unknown"}


def evidence_quality_multiplier(session: Any, ledger=None) -> float:
    try:
        results = _external_results_in_window(session, ledger)
        if not results:
            return 0.0
        return round(sum(TIER_WEIGHTS[r.evidence_tier] * r.evidence_quality for r in results) / len(results), 4)
    except Exception:
        logger.exception("Evidence quality unavailable")
        return 0.0


def evidence_weighted_j(base_j: float, session: Any, ledger=None) -> Dict[str, Any]:
    health = constitutional_health(ledger)
    multiplier = evidence_quality_multiplier(session, ledger)
    valid = isinstance(base_j, (int, float)) and not isinstance(base_j, bool) and math.isfinite(base_j)
    score = max(0.0, base_j) if valid else 0.0
    return {"base_j": base_j if valid else None, "raw_j": base_j if valid else None,
            "constitutional_gate": health["gate"], "evidence_multiplier": multiplier,
            "evidence_weighted_j": round(score * multiplier * health["gate"], 4)}


def learning_reward(session: Any, *, base_j: float, result_id: str = "", tweet_id: str = "", arm: str = "", ledger=None) -> dict:
    """An observed outcome linked to the act is required for promotion.

    A global evidence window cannot launder an unrelated popularity score.
    Negative/failure/inconclusive outcomes count as observed trials with zero
    positive reward. Missing outcomes do not count as observed failures.
    """
    ledger = ledger or get_ledger()
    if constitutional_health(ledger)["gate"] != 1:
        return {"observed": False, "reward": 0.0, "reason": "constitutional_state"}
    try:
        results = _external_results_in_window(session, ledger)
        requested = session.query(ValidationResult).filter(lambda r: r.id == result_id).first() if result_id else None
        requested_hash = (requested.intake_hash if requested and qualifies_as_external(requested, ledger) else "")
        matches = [r for r in results if (result_id and (r.id == result_id or r.intake_hash == requested_hash)
                    and (not arm or (r.metadata or {}).get("learning_arm") == arm)) or
                   (tweet_id and ((r.metadata or {}).get("tweet_id") == tweet_id
                    or f"tweet:{tweet_id}" in r.raw_evidence_refs))]
    except Exception:
        logger.exception("Learning evidence unavailable")
        matches = []
    if not matches:
        return {"observed": False, "reward": 0.0, "reason": "no_linked_external_result"}
    result = sorted(matches, key=lambda r: r.created_at)[-1]
    valid = isinstance(base_j, (float, int)) and not isinstance(base_j, bool) and math.isfinite(base_j)
    reward = max(0.0, min(1.0, base_j)) if valid else 0.0
    if result.result_classification not in {"success", "mixed"}:
        reward = 0.0
    reward *= TIER_WEIGHTS[result.evidence_tier] * result.evidence_quality
    return {"observed": True, "reward": round(reward, 4), "result_id": result.id, "intake_hash": result.intake_hash,
            "result_classification": result.result_classification, "reason": "receipt_backed_observation"}


def institutional_metrics(session: Any, ledger=None, base_j: Optional[float] = None) -> Dict[str, Any]:
    from services.decision_episode import loop_closure_rate
    ledger = ledger or get_ledger()
    all_results = session.query(ValidationResult).all()
    try:
        entries = ledger.entries()
        results = _external_results_in_window(session, ledger)
        qualified_records = ([r for r in all_results if qualifies_as_external(r, ledger, entries=entries)]
                             if ledger.verify_chain()[0] is True else [])
    except Exception:
        logger.exception("Institutional evidence unavailable")
        entries, results, qualified_records = [], [], []
    unique_intakes = {r.intake_hash for r in qualified_records}
    negatives = [r for r in all_results if r.result_classification in {"negative", "failure"}]
    recorded_negative_ids = {e["payload"].get("id") for e in entries
                            if e.get("event") == "validation_result_recorded"
                            and e.get("payload", {}).get("result_classification") in {"negative", "failure"}}
    retained_ids = {r.id for r in negatives} & recorded_negative_ids
    requests = session.query(ApprovalRequest).all()
    decided = [r for r in requests if r.decided_at is not None and r.decided_via != "expiry"]
    latencies = [(r.decided_at-r.created_at).total_seconds() for r in decided]
    reasons = Counter((e.get("payload") or {}).get("reason", "unknown") for e in entries
                      if e.get("event") in {"capability_rejected", "grant_rejected"})
    health = constitutional_health(ledger)
    try:
        closure = loop_closure_rate(session, ledger=ledger)
    except Exception:
        logger.exception("Episode projection unavailable")
        closure = {"episodes": None, "closed": 0, "loop_closure_rate": 0.0, "projection_state": "unknown"}
    metrics = {
        "constitutional_health": health, "evidence_window": evidence_window(session, ledger),
        "evidence_multiplier": evidence_quality_multiplier(session, ledger),
        **closure,
        "validation_results_total": len(results), "records_total": len(all_results),
        "qualified_records_total": len(qualified_records),
        "unique_external_intakes_total": len(unique_intakes),
        "duplicate_external_records_retained": len(qualified_records) - len(unique_intakes),
        "shadow_runs_excluded": sum(is_shadow(r) for r in all_results),
        "unverified_results_retained": sum(not is_shadow(r) and r not in qualified_records for r in all_results),
        "negative_results_retained": len(negatives),
        "negative_retention_rate": len(retained_ids) / len(recorded_negative_ids) if recorded_negative_ids else None,
        "negative_result_retention_rate": len(retained_ids) / len(recorded_negative_ids) if recorded_negative_ids else None,
        "negative_result_share": len(negatives) / len(all_results) if all_results else 0.0,
        "missing_negative_result_ids": sorted(recorded_negative_ids - retained_ids),
        "evidence_tier_distribution": dict(Counter(r.evidence_tier for r in results)),
        "result_classification_distribution": dict(Counter(r.result_classification for r in all_results)),
        "founder_decisions": len(decided),
        "founder_decision_load": sum(r.status in {"pending", "held"} for r in requests),
        "expired_approval_count": sum(r.status == "expired" or r.decided_via == "expiry" for r in requests),
        "median_approval_latency_seconds": statistics.median(latencies) if latencies else None,
        "grant_rejection_count_by_reason": dict(reasons),
        "unauthorized_action_prevention_count": sum(reasons.values()),
        "constitutional_violations": health["breach_events"],
        "performance_gate": health["gate"],
        "qualified_loop_closure_rate": closure.get("loop_closure_rate", 0.0) * health["gate"],
        "qualified_evidence_quality": evidence_quality_multiplier(session, ledger) * health["gate"],
    }
    if base_j is not None:
        metrics["evidence_weighted"] = evidence_weighted_j(base_j, session, ledger)
    return metrics
