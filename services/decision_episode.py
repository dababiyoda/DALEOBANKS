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
import json

from db.models import ApprovalRequest, Idea, OpportunityPacket, ValidationResult, VentureAssessment, MediaAssetDraft
from services.validation_results import qualifies_as_external
from services.ledger import DecisionLedger, get_ledger
from services.venture_protocol import assessment_to_wire, packet_to_wire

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


def _critic_outputs(assessments: list) -> list:
    """Decode bounded contract extensions as data; never evaluate a reason."""
    outputs = []
    kinds = {"market_evidence", "unit_economics", "distribution", "legal_regulatory", "execution", "falsification"}
    for assessment in assessments:
        for reason in assessment.reasons:
            if not isinstance(reason, str) or not reason.startswith("critic.v1:") or len(reason) > 65536:
                continue
            try:
                finding = json.loads(reason[len("critic.v1:"):])
                if (not isinstance(finding, dict) or finding.get("schema_version") != "critic.v1"
                        or finding.get("critic_type") not in kinds
                        or finding.get("severity") not in {"low", "medium", "high"}
                        or not isinstance(finding.get("provenance"), dict)):
                    continue
                outputs.append({"assessment_id": assessment.id, **finding})
            except (TypeError, ValueError):
                continue
    return outputs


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
    approvals = [
        a for a in session.query(ApprovalRequest).all()
        if (a.payload or {}).get("opportunity_packet_id") == packet_id
    ]
    # CapabilityGrant lands in a later stage; tolerate its absence so the
    # projection is honest about what exists rather than what is planned.
    grants: List[Any] = []
    try:
        from db.models import CapabilityGrant  # type: ignore
        grants = [
            g for g in session.query(CapabilityGrant).all()
            if getattr(g, "resource", "") == packet_id
            or (getattr(g, "metadata", {}) or {}).get("opportunity_packet_id") == packet_id
        ]
    except ImportError:
        pass

    drafts = session.query(MediaAssetDraft).filter(
        lambda d: d.source_opportunity_packet_id == packet_id
    ).all()
    related = {packet_id, *(a.id for a in approvals), *(g.id for g in grants),
               *(d.id for d in drafts), *(r.id for r in results), *(a.id for a in assessments)}
    events = _ledger_events_for(ledger, packet_id, related)
    decisions = [e for e in events if e["event"] in
                 ("opportunity_decision", "venture_assessment", "validation_result_recorded")]
    executed = [e for e in events if e["event"] == "publish_result"
                or e["event"].startswith("executed")
                or e["event"] == "execution_receipt"]
    policy_events = [e for e in events if e["event"].startswith("policy")]

    episode: Dict[str, Any] = {
        "id": packet.id,
        "signal": ({"idea_id": idea.id, "raw_text": idea.raw_text} if idea else None),
        "provenance": ({"risk_flags": idea.risk_flags, "created_at": idea.created_at.isoformat()}
                       if idea else None),
        "interpretation": (idea.thesis or None) if idea else None,
        "thesis": packet.core_thesis or None,
        "opportunity_packet": packet_to_wire(packet),
        "venture_assessment": [assessment_to_wire(a) for a in assessments] or None,
        "critic_outputs": _critic_outputs(assessments) or None,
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
        "validation_result": [asdict(r) for r in results] or None,
        "final_decision": (next((r.next_decision for r in reversed(results) if r.next_decision), None)
                           or (assessments[-1].go_no_go if assessments else None)
                           or (packet.status if packet.status != "pending" else None)),
        "causal_note": [r.causal_note for r in results if r.causal_note] or None,
        "policy_impact": policy_events or None,
        "ledger_events": events,
    }
    episode["missing_stages"] = [s for s in STAGES if not episode.get(s)]
    episode["loop_closed"] = "validation_result" not in episode["missing_stages"]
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
