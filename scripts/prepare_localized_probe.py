"""Prepare/check an inert experiment review bundle. Never touches a live queue.

Requires the exact-authority stage's services.execution_scope.payload_hash.
No adapter, app, scheduler, notification, grant mint or execution import exists.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from db.models import ApprovalRequest, Idea, MediaAssetDraft, OpportunityPacket
from services.execution_scope import payload_hash
from services.venture_protocol import packet_to_wire, validate_assessment_wire

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "docs/experiments/localized-education-probe-20261129"
EXPERIMENT = "DB-ES-PROBE-20261129"
PREPARED_AT = datetime(2026, 11, 29, 23, 58, 4, tzinfo=UTC)
APPROVAL_CODE = "ES01"


def stable_id(kind: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"daleobanks:{EXPERIMENT}:{kind}"))


def encoded(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False,
                      default=lambda item: item.isoformat() if isinstance(item, datetime) else str(item)) + "\n"


def artifacts() -> dict[str, str]:
    if os.getenv("LIVE", "false").lower().strip() not in {"false", "0", "no", "off", ""}:
        raise ValueError("Preparation refuses an armed environment; no state was changed")
    spec = json.loads((BUNDLE / "specification.json").read_text(encoding="utf-8"))
    text = (BUNDLE / "post.txt").read_text(encoding="utf-8")
    if text != spec["exact_content"] or text != text.strip() or len(text) > 280:
        raise ValueError("Frozen content mismatch or post length invalid")
    # The reviewed text is fixed, not an untrusted prompt for arbitrary generation.
    if any(token in text.lower() for token in ("https://", "http://", "compra ", "invierte ",
            "vende ", "ganancia garantizada", "ingreso garantizado", "rentabilidad garantizada")):
        raise ValueError("Public probe content violates its no-link/no-advice scope")
    if not text.endswith("Educación general; no asesoría financiera."):
        raise ValueError("Educational disclosure missing")
    if "Sin datos personales:" not in text:
        raise ValueError("Public privacy instruction missing")
    payload = {"text": text, "kind": "post", "in_reply_to": None,
               "quote_to": None, "media_ids": []}
    digest = payload_hash(payload)
    content_digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if (digest != spec["payload_sha256"] or content_digest != spec["content_sha256"]):
        raise ValueError("Frozen hash mismatch; content changes require a new review")
    scope = {
        "action_type": "publish_post", "resource_type": "media_draft",
        "resource": stable_id("draft"), "platform": "x", "account_lane_id": None,
        "account_id": None, "target": None, "payload_sha256": digest,
        "maximum_uses": 1, "max_cost": 0.0, "currency": "USD",
        "valid_from": None, "expires_at": None, "trace_id": stable_id("trace"),
    }
    blockers = ["Existing authentic account ownership and numeric X account ID unverified",
                "Existing registered account-lane ID not designated",
                "Exact UTC one-use execution window not selected",
                "Live adapter readiness not verified",
                "Exact human cost attestation and verified zero incremental pricing reference missing"]
    request = ApprovalRequest(
        id=stable_id("approval"), code=APPROVAL_CODE, kind="publish", priority="P2",
        summary="Review one Spanish finance-education post; identity/window preflight blocked",
        payload={"experiment_ref": EXPERIMENT, "draft_id": stable_id("draft"),
            "opportunity_packet_id": stable_id("packet"), "execution_scope": None,
            "scope_template": scope, "cost_attestation": None, "proposed_handle": "@DaLeoBanks",
            "content_sha256": content_digest, "payload_sha256": digest,
            "execution_payload": payload, "blocking_prerequisites": blockers},
        rationale="Observe voluntary public learning signals; a single post cannot prove localization superiority.",
        strongest_objection=spec["strongest_objection"], status="pending",
        created_at=PREPARED_AT, expires_at=PREPARED_AT + timedelta(hours=72),
    )
    assessment_path = BUNDLE / "venture-assessment.json"
    assessment = json.loads(assessment_path.read_text(encoding="utf-8"))
    validate_assessment_wire(assessment)
    if assessment["opportunity_packet_id"] != stable_id("packet"):
        raise ValueError("Underwriting snapshot belongs to a different opportunity")
    if payload_hash(assessment) != spec["underwriting_assessment_sha256"]:
        raise ValueError("Underwriting snapshot changed after review")
    critics = [json.loads(reason[len("critic.v1:"):]) for reason in assessment["reasons"]
               if reason.startswith("critic.v1:")]
    if len(critics) != 6 or len({critic["critic_type"] for critic in critics}) != 6:
        raise ValueError("Six distinct structured critics required for review")
    result = {
        "idempotency_key": EXPERIMENT + ":outcome:v1",
        "attest_external_evidence": False,
        "opportunity_packet_id": stable_id("packet"), "venture_assessment_id": assessment["id"],
        "experiment_ref": EXPERIMENT, "capability_grant_id": None, "account_lane_id": None,
        "validation_type": "content_probe", "hypothesis": spec["testable_hypothesis"],
        "intervention": text, "observation_window_start": None, "observation_window_end": None,
        "success_threshold": spec["success_threshold"], "failure_threshold": spec["failure_threshold"],
        "measured_outcomes": {"substantive_public_replies": None,
            "voluntary_deeper_resource_requests": None, "testable_objections": None,
            "substantive_replies_showing_understanding": None, "likes_diagnostic_only": None,
            "misunderstanding_reports": None, "trust_harm_reports": None},
        "raw_evidence_refs": [], "evidence_tier": None, "evidence_quality": None,
        "confounders": spec["confounders"], "result_classification": None,
        "causal_note": "No control/baseline/randomization: cannot attribute a result to Spanish localization or establish superiority.",
        "economic_result": "No sale, spend, revenue or economic outcome requested or observed.",
        "trust_result": None, "objections": [], "qualitative_notes": None, "next_decision": None,
        "trace_id": stable_id("trace"), "metadata": {"mode": "unknown",
            "evidence_origin": "unknown", "external": None, "evidence_verified": None,
            "operator_review_status": "pending",
            "learning_arm": "POST_PROPOSAL", "template_only": True,
            "observation_hours": 72, "external_experiment_executed": False},
    }
    grant = {"status": "NOT_MINTED", "approval_request_id": request.id,
        "approval_code": request.code, "operator": "Alfonso Lopez",
        "uses_consumed": 0, "scope_template": scope, "cost_attestation": None,
        "cost_attestation_template": {"schema_version": "provider-cost.v1",
            "platform": "x", "action_type": "publish_post", "account_id": None,
            "currency": "USD", "incremental_cost_ceiling": 0.0,
            "pricing_reference": None, "valid_until": None},
        "blocking_prerequisites": blockers,
        "instruction": "Null fields are deliberate rejection conditions. Freeze the complete actual scope, refresh the pending request, then obtain a fresh exact human decision. Never mint from this artifact."}
    preflight = {
        "experiment_ref": EXPERIMENT, "status": "PREPARED_WITH_BLOCKING_PREREQUISITES",
        "execution_ready": False, "content_frozen": True, "codepoint_length": len(text),
        "content_sha256": content_digest, "payload_sha256": digest,
        "finance_review": "PASS_FOR_EXACT_FROZEN_TEXT_ONLY",
        "evidence_review": "Primary sources support the reserve/debt premise; audience demand and comparative benefit remain unproven",
        "underwriting_verdict": assessment["go_no_go"], "underwriting_is_external_evidence": False,
        "identity_gate": "UNKNOWN", "exact_account_lane": "UNKNOWN", "execution_window": "UNKNOWN",
        "cost_ceiling_usd": 0, "actual_platform_cost": "UNVERIFIED", "cost_attestation": "MISSING",
        "pricing_reference": None, "adapter_readiness": "UNVERIFIED",
        "observation_plan": "READY_72_HOURS_FROM_VERIFIED_PUBLICATION_RECEIPT",
        "hidden_followup_actions": [], "grant_status": "NOT_MINTED", "live_changed": False,
        "runtime_approval_queue_written": False, "public_experiment_executed": False,
        "approval_request_id": request.id, "approval_request_code": request.code,
        "approval_request_expires_at": request.expires_at.isoformat(),
        "blocking_prerequisites": blockers,
    }
    idea = Idea(id=stable_id("idea"), raw_text=spec["research_hypothesis"],
        thesis=spec["testable_hypothesis"], status="refined", created_at=PREPARED_AT)
    packet = OpportunityPacket(id=stable_id("packet"), source="operator_mandate",
        source_ref=idea.id, signal_type="operator_thought",
        observed_pain="Educational hypothesis only: emergency expenses can create dependence on debt; no account-audience demand has been observed.",
        core_thesis=spec["testable_hypothesis"], audience=spec["audience"],
        cultural_context="Plain Spanish from Alfonso's actual language ability; no invented cultural authority",
        language="es", customer_segment="Unvalidated voluntary readers",
        buyer_type="none: no sale requested", urgency="low",
        evidence=["https://www.consumerfinance.gov/an-essential-guide-to-building-an-emergency-fund/",
                  "https://files.consumerfinance.gov/f/documents/cfpb_ymyg_a-financial-empowerment-toolkit_es.pdf"],
        possible_offer="General education only; no commercial offer", monetization_paths=[],
        risk_flags=["finance_education_only", "audience_demand_unvalidated", "account_identity_unverified"],
        smallest_validation_action="One separately authorized frozen Spanish post; passive 72-hour observation; no automatic followup",
        confidence=0.0, status="pending", created_at=PREPARED_AT)
    provenance = json.loads((BUNDLE / "underwriting-provenance.json").read_text(encoding="utf-8"))
    if (payload_hash(packet_to_wire(packet)) != provenance["opportunity_packet_sha256"]
            or payload_hash(assessment) != provenance["assessment_sha256"]):
        raise ValueError("Underwriting input or assessment changed after review")
    draft = MediaAssetDraft(id=stable_id("draft"), source_opportunity_packet_id=packet.id,
        source_thought=idea.thesis, account_lane="UNASSIGNED", platform="x", language="es",
        cultural_context="Plain Spanish; no ethnicity or nationality claim", format="post",
        title=spec["name"], draft_text=text, cta="Voluntary public question, without personal data",
        disclosure_needed=True, risk_level="low", approval_status="pending", created_at=PREPARED_AT)
    source = {"id": stable_id("source"), "kind": "operator_mandate",
        "trace_id": stable_id("trace"), "created_at": PREPARED_AT.isoformat(),
        "source_reference": spec["lineage"]["source"], "public_signal_observed": False,
        "context": "The audience-effect hypothesis comes from the operator mandate, not an invented public signal.",
        "evidence_references": ["CFPB-EMERGENCY-GUIDE", "CFPB-SU-DINERO-SUS-METAS"]}
    preview = {"projection_only": True, "canonical_runtime_records_imported": False,
        "experiment_ref": EXPERIMENT, "trace_id": stable_id("trace"),
        "source_signal": source["id"], "idea": idea.id, "opportunity_packet": packet.id,
        "opportunity_decision": "pending", "venture_assessment": assessment["id"],
        "underwriting_verdict": assessment["go_no_go"], "critic_outputs": critics,
        "validation_plan": spec["evidence_capture"], "approval_request": request.id,
        "capability_grant": None, "execution_receipt": None, "validation_result": None,
        "final_decision": None, "loop_closed": False,
        "missing_stages": ["account_identity_verification", "canonical_runtime_intake",
            "exact_execution_scope", "human_approval", "capability_grant",
            "execution_receipt", "validation_result", "external_outcome_evidence"]}
    return {
        "episode-preview.json": encoded(preview),
        "source-signal.json": encoded(source), "idea.json": encoded(asdict(idea)),
        "opportunity-packet.json": encoded(packet_to_wire(packet)),
        "media-draft.json": encoded(asdict(draft)),
        "publication-payload.json": encoded(payload),
        "approval-request.json": encoded(asdict(request)),
        "capability-grant-request.json": encoded(grant),
        "planned-validation-result.json": encoded(result),
        "preflight.json": encoded(preflight),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify existing review artifacts without writing")
    args = parser.parse_args()
    prepared = artifacts()
    for name, content in prepared.items():
        path = BUNDLE / name
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                raise ValueError(f"Prepared artifact differs: {name}")
        else:
            path.write_text(content, encoding="utf-8")
    print(json.dumps({"files_checked" if args.check else "files_prepared": len(prepared),
        "experiment": EXPERIMENT, "approval_request_id": stable_id("approval"),
        "code": APPROVAL_CODE, "execution_ready": False, "grant_status": "NOT_MINTED"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
