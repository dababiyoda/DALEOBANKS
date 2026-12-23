"""DecisionEpisode: a read-model projection over canonical records.

One episode per OpportunityPacket, linking signal → provenance →
interpretation → thesis → packet → assessments → human decisions →
capability grants → executed actions → validation results → causal notes
→ policy impact. The projection reads the in-memory store and the
hash-chained ledger; it never mutates either. Killed, deferred, and
negative-outcome episodes are episodes — missing stages are named
explicitly rather than hidden.

Post-hoc reinterpretation creates new ValidationResult/ledger records;
history is never rewritten here.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from dataclasses import asdict

from db.models import ApprovalRequest, Idea, OpportunityPacket, ValidationResult, VentureAssessment, MediaAssetDraft
from services.validation_results import qualifies_as_external
from services.ledger import DecisionLedger, get_ledger
from services.logging_utils import get_logger
from services.venture_protocol import (
    assessment_provenance,
    assessment_to_view,
    is_authoritative_wmi_assessment,
    is_simulated_assessment,
    packet_to_wire,
)

logger = get_logger(__name__)

# The canonical stage names, in loop order. A stage absent from an episode
# appears in missing_stages so incompleteness is visible, not silent.
STAGES = (
    "signal",
    "provenance",
    "interpretation",
    "thesis",
    "opportunity_packet",
    "venture_assessment",
    "critic_outputs",
    "validation_plan",
    "human_decision",
    "capability_grant",
    "media_draft",
    "executed_action",
    "validation_result",
    "causal_note",
    "final_decision",
    "policy_impact",
)


def _ledger_events_for(ledger: DecisionLedger, packet_id: str, related: set[str]) -> List[Dict[str, Any]]:
    events = []
    for entry in ledger.entries():
        payload = entry.get("payload") or {}
        references = [payload.get(key) for key in (
            "id", "packet_id", "opportunity_packet_id", "grant_id", "capability_grant_id",
            "approval_request_id", "resource", "draft_id", "validation_result_id",
        )]
        if any(isinstance(ref, str) and ref in related for ref in references):
            events.append({"event": entry.get("event"), "ts": entry.get("ts"),
                           "payload": payload, "receipt_hash": entry.get("hash")})
    return events


def _critic_outputs(assessments: list) -> tuple[list, list]:
    from services.critic_findings import decode_findings
    outputs, errors = [], []
    for assessment in assessments:
        try:
            outputs.extend({"assessment_id": assessment.id, **finding}
                           for finding in decode_findings(assessment.reasons))
        except (TypeError, ValueError):
            errors.append({"assessment_id": assessment.id, "state": "invalid_or_incomplete"})
    return outputs, errors


def _execution_projection(events: list, *, ledger_verified: bool) -> dict:
    """Keep last-mile uncertainty stronger than an outer wrapper's dry run."""
    receipts = [e for e in events if e["event"] in
                {"external_execution_prepared", "external_execution_result"}]
    attempts = {}
    for index, entry in enumerate(receipts):
        payload = entry["payload"]
        execution_id = payload.get("execution_id")
        if not isinstance(execution_id, str) or not execution_id:
            execution_id = "receipt:" + (entry.get("receipt_hash") or str(index))
        attempt = attempts.setdefault(execution_id, {
            "execution_id": execution_id, "prepared": False, "receipt_hashes": [], "reported_outcomes": [],
        })
        attempt["receipt_hashes"].append(entry.get("receipt_hash"))
        if entry["event"] == "external_execution_prepared":
            attempt["prepared"] = True
        else:
            outcome = payload.get("outcome")
            attempt["reported_outcomes"].append(
                outcome if isinstance(outcome, str) and outcome in
                {"succeeded", "definitely_not_executed", "unknown"} else "unknown")
    for attempt in attempts.values():
        outcomes = set(attempt["reported_outcomes"])
        attempt["outcome"] = ("missing" if not outcomes else
                              next(iter(outcomes)) if len(outcomes) == 1 else "unknown")
        attempt["outcome_resolved"] = ledger_verified and attempt["outcome"] in {
            "succeeded", "definitely_not_executed"}
    states = {attempt["outcome"] for attempt in attempts.values()}
    state = ("unverifiable" if not ledger_verified else "unknown" if "unknown" in states else
             "missing" if "missing" in states else next(iter(states)) if len(states) == 1 else
             "mixed" if states else "not_prepared")
    return {
        "execution_receipts": receipts,
        "execution_attempts": list(attempts.values()),
        "execution_state": state,
        "execution_receipts_verified": ledger_verified,
        "execution_outcome_unresolved": not ledger_verified or any(
            not attempt["outcome_resolved"] for attempt in attempts.values()),
        "unresolved_execution_ids": [key for key, attempt in attempts.items() if not attempt["outcome_resolved"]],
    }


def _approval_for_episode(approval: Any, packet_id: str, resources: set) -> bool:
    payload = approval.payload if isinstance(approval.payload, dict) else {}
    scope = payload.get("execution_scope")
    return payload.get("opportunity_packet_id") == packet_id or (
        isinstance(scope, dict) and isinstance(scope.get("resource"), str) and scope["resource"] in resources)


def build_episode(
    session: Any,
    packet_id: str,
    ledger: Optional[DecisionLedger] = None,
) -> Optional[Dict[str, Any]]:
    ledger = ledger or get_ledger()
    packet = session.query(OpportunityPacket).filter(lambda p: p.id == packet_id).first()
    if packet is None:
        return None

    idea = None
    if packet.source_ref:
        idea = session.query(Idea).filter(lambda i: i.id == packet.source_ref).first()

    assessments = session.query(VentureAssessment).filter(
        lambda a: a.opportunity_packet_id == packet_id
    ).all()
    results = session.query(ValidationResult).filter(
        lambda r: r.opportunity_packet_id == packet_id
    ).all()
    drafts = session.query(MediaAssetDraft).filter(
        lambda d: d.source_opportunity_packet_id == packet_id
    ).all()
    resources = {packet_id, *(draft.id for draft in drafts)}
    approvals = [
        a for a in session.query(ApprovalRequest).all()
        if _approval_for_episode(a, packet_id, resources)
    ]
    # CapabilityGrant lands in a later stage; tolerate its absence so the
    # projection is honest about what exists rather than what is planned.
    grants: List[Any] = []
    try:
        from db.models import CapabilityGrant  # type: ignore
        grants = [
            g for g in session.query(CapabilityGrant).all()
            if getattr(g, "resource", "") in resources
            or (getattr(g, "metadata", {}) or {}).get("opportunity_packet_id") == packet_id
        ]
    except ImportError:
        pass

    related = {packet_id, *(a.id for a in approvals), *(g.id for g in grants),
               *(d.id for d in drafts), *(r.id for r in results), *(a.id for a in assessments)}
    try:
        events = _ledger_events_for(ledger, packet_id, related)
        ledger_verified = ledger.verify_chain()[0] is True
    except Exception:
        logger.exception("Episode execution receipts could not be read or verified")
        events, ledger_verified = [], False
    decisions = [e for e in events if e["event"] in
                 ("opportunity_decision", "venture_assessment", "validation_result_recorded")]
    executed = [e for e in events if e["event"] == "publish_result"
                or isinstance(e["event"], str) and e["event"].startswith("executed")
                or e["event"] in {"execution_receipt", "external_execution_result"}]
    policy_events = [e for e in events if e["event"].startswith("policy")]

    critics, critic_errors = _critic_outputs(assessments)
    episode: Dict[str, Any] = {
        "id": packet.id,
        "signal": ({"idea_id": idea.id, "raw_text": idea.raw_text} if idea else None),
        "provenance": ({"risk_flags": idea.risk_flags, "created_at": idea.created_at.isoformat()}
                       if idea else None),
        "interpretation": (idea.thesis or None) if idea else None,
        "thesis": packet.core_thesis or None,
        "opportunity_packet": packet_to_wire(packet),
        "venture_assessment": [assessment_to_view(a) for a in assessments] or None,
        "critic_outputs": critics or None,
        "critic_output_errors": critic_errors,
        "validation_plan": [{"assessment_id": a.id, "steps": a.validation_plan}
                            for a in assessments if a.validation_plan] or None,
        "opportunity_decision": packet.status,
        "human_decision": ({
            "packet_status": packet.status,
            "approval_requests": [{
                "id": a.id, "kind": a.kind, "status": a.status,
                "summary": a.summary, "payload": a.payload,
                "strongest_objection": a.strongest_objection,
                "created_at": a.created_at.isoformat(),
                "decided_at": a.decided_at.isoformat() if a.decided_at else None,
            } for a in approvals],
            "ledger_decisions": decisions,
        } if (approvals or decisions or packet.status != "pending") else None),
        "capability_grant": ([asdict(g) for g in grants] or None),
        "media_draft": ([asdict(d) for d in drafts] or None),
        "executed_action": executed or None,
        **_execution_projection(events, ledger_verified=ledger_verified),
        "validation_result": [asdict(r) for r in results] or None,
        "final_decision": (next((r.next_decision for r in reversed(results) if r.next_decision), None)
                           or (assessments[-1].go_no_go if assessments else None)
                           or (packet.status if packet.status != "pending" else None)),
        "causal_note": [r.causal_note for r in results if r.causal_note] or None,
        "policy_impact": policy_events or None,
        "ledger_events": events,
    }
    if executed and episode["execution_state"] == "not_prepared":
        episode["execution_state"] = "legacy_unclassified"
        episode["execution_outcome_unresolved"] = True
    episode["missing_stages"] = [s for s in STAGES if not episode.get(s)]
    episode["loop_closed"] = "validation_result" not in episode["missing_stages"]
    # An episode can carry a complete-looking assessment stage that no external
    # system ever produced. "Assessed" and "assessed by WMI" are different
    # claims, and only the second one says anything about the world — so the
    # episode states which one it holds rather than leaving a reader to infer it.
    episode["assessment_provenance"] = [assessment_provenance(a) for a in assessments]
    episode["externally_assessed"] = any(
        is_authoritative_wmi_assessment(a) for a in assessments
    )
    episode["simulated_assessment_count"] = sum(
        1 for a in assessments if is_simulated_assessment(a)
    )
    # A loop closed only by shadow rehearsals proved the plumbing, not the
    # market. Keep the two visibly distinct.
    external = [r for r in results if qualifies_as_external(r, ledger)]
    simulated = [r for r in results if (r.metadata or {}).get("mode") in {"shadow", "simulation", "synthetic"}]
    episode["unverified_result_ids"] = [r.id for r in results if r not in external and r not in simulated]
    episode["externally_closed"] = bool(external)
    episode["shadow_only"] = bool(results) and len(simulated) == len(results)
    return episode


def list_episodes(session: Any, ledger: Optional[DecisionLedger] = None) -> List[Dict[str, Any]]:
    packets = session.query(OpportunityPacket).all()
    episodes = []
    for packet in sorted(packets, key=lambda p: p.created_at, reverse=True):
        built = build_episode(session, packet.id, ledger=ledger)
        if built is not None:
            episodes.append(built)
    return episodes


def loop_closure_rate(session: Any, ledger: Optional[DecisionLedger] = None) -> Dict[str, Any]:
    episodes = list_episodes(session, ledger=ledger)
    closed = sum(1 for e in episodes if e["externally_closed"])
    return {
        "episodes": len(episodes),
        "total_episodes": len(episodes),
        "closed_loops": closed,
        "episodes_missing_outcome_evidence": sum(not e["externally_closed"] for e in episodes),
        "killed_episode_count": sum(e["final_decision"] in {"kill", "killed", "rejected"} for e in episodes),
        "deferred_episode_count": sum(e["final_decision"] in {"defer", "deferred", "held"} for e in episodes),
        "closed": closed,
        "shadow_closed": sum(1 for e in episodes if e["shadow_only"]),
        "loop_closure_rate": (closed / len(episodes)) if episodes else 0.0,
    }


__all__ = ["STAGES", "build_episode", "list_episodes", "loop_closure_rate"]
