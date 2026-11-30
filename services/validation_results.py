"""Validated, inert result intake and receipt-backed evidence qualification.

A record is an operator attestation, never proof that a payment or a causal
claim is true. Unverified/legacy and simulated records remain visible but
cannot promote institutional performance. The object store plus ledger are
not a distributed transaction; the receipt is written first and failed
snapshot writes remove the candidate from the live store.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from dataclasses import asdict, fields
from datetime import UTC, datetime
from typing import Any

from db.models import AccountLane, CapabilityGrant, OpportunityPacket, ValidationResult, VentureAssessment
from services.ledger import get_ledger
from services.logging_utils import get_logger
from services.prompt_firewall import get_firewall
from services.raw_vault import get_raw_vault
from services.venture_protocol import ALLOWED_EVIDENCE_TIERS, ALLOWED_RESULT_CLASSIFICATIONS

logger = get_logger(__name__)
_INTAKE_LOCK = threading.RLock()
_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_INTERNAL_ORIGINS = frozenset({
    "internal", "model", "llm", "synthetic", "simulation", "simulated", "shadow",
    "unverified", "unknown", "self_authored", "model_generated", "agent_generated",
    "internal_activity", "unverified_hypothesis",
})


class ResultIntakeError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def _canonical(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                          allow_nan=False, default=lambda v: v.isoformat() if isinstance(v, datetime) else str(v))
    except (TypeError, ValueError) as exc:
        raise ResultIntakeError("Result must contain finite JSON values") from exc


def result_hash(result: ValidationResult) -> str:
    payload = asdict(result)
    payload.pop("record_hash", None)
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def _intake_hash(data: dict) -> str:
    return hashlib.sha256(_canonical({k: v for k, v in data.items()
                                     if k != "idempotency_key"}).encode("utf-8")).hexdigest()


def attest_result_intake(data: dict, *, context: Any, ledger=None) -> str:
    """Record an authenticated operator's explicit evidence attestation.

    Only the admin HTTP boundary calls this for a deliberate attestation
    request. A service result or an arbitrary ``operator`` string cannot
    certify itself. This records the human's review; it does not independently
    verify a payment, open a reference, or authorize an external action.
    """
    from services.security import RequestContext
    if (not isinstance(context, RequestContext) or "admin" not in context.roles
            or not context.subject or context.subject == "anonymous"):
        raise ResultIntakeError("External evidence attestation requires an authenticated human operator", 403)
    ledger = ledger or get_ledger()
    try:
        if ledger.verify_chain()[0] is not True:
            raise ResultIntakeError("Ledger integrity failed", 503)
        fingerprint = _intake_hash(data)
        for entry in ledger.replay("operator_evidence_attested"):
            payload = entry.get("payload") or {}
            if payload.get("intake_hash") == fingerprint and payload.get("operator") == context.subject:
                return entry["hash"]
        return ledger.record("operator_evidence_attested", {
            "intake_hash": fingerprint, "operator": context.subject,
            "trace_id": data.get("trace_id", ""), "request_id": context.request_id,
            "evidence_tier": data.get("evidence_tier", ""),
            "external_action_authorized": False,
        })["hash"]
    except ResultIntakeError:
        raise
    except Exception as exc:
        logger.exception("Operator evidence attestation unavailable")
        raise ResultIntakeError("Operator evidence attestation unavailable", 503) from exc


def _operator_attested(receipt_hash: str, intake_hash: str, operator: str, entries: list) -> bool:
    return bool(receipt_hash) and any(
        entry.get("hash") == receipt_hash and entry.get("event") == "operator_evidence_attested"
        and (entry.get("payload") or {}).get("intake_hash") == intake_hash
        and (entry.get("payload") or {}).get("operator") == operator
        and (entry.get("payload") or {}).get("external_action_authorized") is False
        for entry in entries
    )


def _contradictory_provenance(metadata: dict) -> bool:
    """Recognized provenance flags are typed claims, not free-form prose."""
    for key, value in metadata.items():
        if key in {"external", "is_external", "verified", "evidence_verified"} and value is not True:
            return True
        if key in {"internal", "synthetic", "simulated", "model_generated", "self_authored"} and value is not False:
            return True
        if key in {"origin", "source", "source_type", "evidence_origin", "evidence_status", "provenance_status"}:
            if isinstance(value, str) and value.strip().lower().replace("-", "_").replace(" ", "_") in _INTERNAL_ORIGINS:
                return True
        if key in {"provenance", "evidence_attestation", "payment_verification"}:
            if not isinstance(value, dict) or _contradictory_provenance(value):
                return True
    return False


def _provenance_admitted(result: ValidationResult) -> bool:
    metadata = result.metadata
    return (isinstance(metadata, dict) and metadata.get("mode") == "observed"
            and metadata.get("evidence_origin") == "external"
            and metadata.get("external") is True and metadata.get("evidence_verified") is True
            and not _contradictory_provenance(metadata))


def _payment_admitted(result: ValidationResult) -> bool:
    """Reserve the strongest tier for coherent reviewed transaction evidence."""
    review = result.metadata.get("payment_verification")
    outcomes = result.measured_outcomes
    if not isinstance(review, dict) or not isinstance(outcomes, dict):
        return False
    amount, count, currency = outcomes.get("revenue_amount"), outcomes.get("paid_count"), outcomes.get("currency")
    if (isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(amount)
            or amount <= 0 or type(count) is not int or count <= 0
            or not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency)):
        return False
    refs = review.get("receipt_refs")
    return (review.get("status") == "settled"
            and review.get("method") == "operator_transaction_review"
            and review.get("verified_by") == result.recorded_by
            and type(review.get("count")) is int and review["count"] == count
            and not isinstance(review.get("amount"), bool) and review.get("amount") == amount
            and review.get("currency") == currency and isinstance(refs, list) and bool(refs)
            and len(refs) == len(set(refs))
            and all(isinstance(ref, str) and ref.strip() and ref in result.raw_evidence_refs for ref in refs))


def parse_window(start: str, end: str) -> tuple[datetime, datetime]:
    try:
        first, last = datetime.fromisoformat(start), datetime.fromisoformat(end)
        if first.utcoffset() is None or last.utcoffset() is None:
            raise ValueError("timezone required")
        if last < first or last > datetime.now(UTC):
            raise ValueError("window must be completed and ordered")
    except (TypeError, ValueError) as exc:
        raise ResultIntakeError("Observation window requires ordered, completed, timezone-aware timestamps") from exc
    return first, last


def _sanitize(value: Any) -> Any:
    firewall = get_firewall()
    if isinstance(value, str):
        return firewall.sanitize(value).strip()
    if isinstance(value, dict):
        return {firewall.sanitize(str(k)): _sanitize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize(v) for v in value]
    return value


def _validate(data: dict, session: Any) -> None:
    if data.get("result_classification") not in ALLOWED_RESULT_CLASSIFICATIONS:
        raise ResultIntakeError("Unknown result_classification")
    if data.get("evidence_tier") not in ALLOWED_EVIDENCE_TIERS:
        raise ResultIntakeError("Unknown evidence_tier")
    quality = data.get("evidence_quality")
    if isinstance(quality, bool) or not isinstance(quality, (float, int)) or not math.isfinite(quality) or not 0 <= quality <= 1:
        raise ResultIntakeError("evidence_quality must be finite and within [0, 1]")
    parse_window(data.get("observation_window_start", ""), data.get("observation_window_end", ""))
    packet = session.query(OpportunityPacket).filter(lambda p: p.id == data["opportunity_packet_id"]).first()
    if packet is None:
        raise ResultIntakeError("Unknown opportunity_packet_id")
    if data.get("venture_assessment_id"):
        assessment = session.query(VentureAssessment).filter(lambda a: a.id == data["venture_assessment_id"]).first()
        if assessment is None or assessment.opportunity_packet_id != packet.id:
            raise ResultIntakeError("Assessment does not belong to this opportunity")
    if data.get("account_lane_id"):
        if session.query(AccountLane).filter(lambda a: a.id == data["account_lane_id"]).first() is None:
            raise ResultIntakeError("Unknown account_lane_id")
    if data.get("capability_grant_id"):
        grant = session.query(CapabilityGrant).filter(lambda g: g.id == data["capability_grant_id"]).first()
        if grant is None:
            raise ResultIntakeError("Unknown capability_grant_id")
        if grant.resource != packet.id and (grant.metadata or {}).get("opportunity_packet_id") != packet.id:
            raise ResultIntakeError("Grant does not belong to this opportunity")
        if grant.account_lane_id != data.get("account_lane_id", ""):
            raise ResultIntakeError("Grant and result account lanes differ")
        if grant.trace_id != data.get("trace_id", ""):
            raise ResultIntakeError("Grant and result traces differ")
    refs = data.get("raw_evidence_refs", [])
    if any(not isinstance(ref, str) or not ref.strip() or len(ref) > 2048 for ref in refs):
        raise ResultIntakeError("Evidence references must be non-empty bounded strings")
    origin = (data.get("metadata") or {}).get("mode", "observed")
    if origin not in {"observed", "shadow", "simulation", "synthetic", "unknown"}:
        raise ResultIntakeError("Unknown result mode")


def record_result(session: Any, data: dict, *, operator: str, ledger=None,
                  operator_attestation_receipt: str = "") -> tuple[ValidationResult, bool]:
    """Return (canonical record, duplicate). Never invokes a model or adapter.

    Identical payloads collapse even without a caller key. Reusing an explicit
    key for changed data is a conflict. The key survives restarts with the
    existing durable snapshot; this service does not rely on a process cache.
    """
    ledger = ledger or get_ledger()
    data = dict(data)
    explicit_key = data.pop("idempotency_key", "")
    raw = _canonical(data)
    intake_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    key = explicit_key or intake_hash
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise ResultIntakeError("Malformed idempotency_key")
    with _INTAKE_LOCK:
        try:
            intact, _ = ledger.verify_chain()
        except Exception as exc:
            logger.exception("Result intake cannot verify ledger")
            raise ResultIntakeError("Ledger state unavailable", 503) from exc
        if not intact:
            raise ResultIntakeError("Ledger integrity failed", 503)
        _validate(data, session)
        aliases = [entry.get("payload") or {} for entry in ledger.replay("validation_result_duplicate_returned")
                   if (entry.get("payload") or {}).get("idempotency_key") == key]
        if aliases:
            if any(alias.get("intake_hash") != intake_hash for alias in aliases):
                raise ResultIntakeError("Idempotency key already names a different result", 409)
            old = session.query(ValidationResult).filter(lambda r: r.id == aliases[0].get("id")).first()
            if (old is None or old.intake_hash != intake_hash or old.record_hash != result_hash(old)
                    or any(alias.get("id") != old.id for alias in aliases)):
                raise ResultIntakeError("Stored result replay state unavailable", 503)
            return old, True
        old = session.query(ValidationResult).filter(lambda r: r.idempotency_key == key).first()
        if old is not None:
            if old.intake_hash != intake_hash:
                raise ResultIntakeError("Idempotency key already names a different result", 409)
            if old.record_hash != result_hash(old):
                raise ResultIntakeError("Stored result integrity failed", 503)
            return old, True
        # A caller-selected retry key cannot manufacture another observation.
        # An unverified service record may still receive one later human
        # review as a new immutable record; an already-qualified intake cannot.
        for prior in session.query(ValidationResult).all():
            if prior.intake_hash == intake_hash and qualifies_as_external(prior, ledger):
                try:
                    ledger.record("validation_result_duplicate_returned", {
                        "id": prior.id, "intake_hash": intake_hash, "idempotency_key": key,
                        "trace_id": prior.trace_id,
                    })
                except Exception as exc:
                    logger.exception("Result replay receipt unavailable")
                    raise ResultIntakeError("Result replay receipt unavailable", 503) from exc
                return prior, True
        vault_id = get_raw_vault().deposit(source="validation_result", text=raw, actor=operator,
                                          raw_ref=key, meta={"trace_id": data.get("trace_id", "")})
        if not vault_id:
            raise ResultIntakeError("Raw evidence vault unavailable", 503)
        allowed = {f.name for f in fields(ValidationResult)} - {
            "id", "idempotency_key", "intake_hash", "record_hash", "raw_vault_id", "recorded_by",
            "provenance_status", "operator_attestation_receipt", "created_at",
        }
        cleaned = {k: _sanitize(v) for k, v in data.items() if k in allowed}
        # Reference bytes are provenance identifiers, not prompt material. Keep
        # exactly what the operator supplied; never fetch or execute them here.
        cleaned["raw_evidence_refs"] = list(data.get("raw_evidence_refs", []))
        metadata = dict(cleaned.get("metadata") or {})
        metadata["intake_injection_scan"] = get_firewall().scan(raw)
        cleaned["metadata"] = metadata
        observed = metadata.get("mode", "observed") == "observed"
        attested = _operator_attested(operator_attestation_receipt, intake_hash, operator, ledger.entries())
        result = ValidationResult(**cleaned, recorded_by=operator, idempotency_key=key,
                                  intake_hash=intake_hash, raw_vault_id=vault_id,
                                  operator_attestation_receipt=operator_attestation_receipt if attested else "",
                                  provenance_status=("operator_attested" if observed and attested else
                                                     "unverified" if observed else "simulated"))
        result.record_hash = result_hash(result)
        try:
            ledger.record("validation_result_recorded", {
                "id": result.id, "opportunity_packet_id": result.opportunity_packet_id,
                "result_classification": result.result_classification,
                "evidence_tier": result.evidence_tier, "evidence_quality": result.evidence_quality,
                "record_hash": result.record_hash, "intake_hash": intake_hash,
                "raw_vault_id": vault_id, "trace_id": result.trace_id,
            })
        except Exception as exc:
            logger.exception("Validation receipt write failed")
            raise ResultIntakeError("Validation receipt unavailable", 503) from exc
        try:
            session.add(result)
            session.commit()
        except Exception as exc:
            session.delete(result)
            logger.exception("Validation snapshot write failed")
            try:
                ledger.record("validation_result_storage_failed", {"id": result.id, "trace_id": result.trace_id})
            except Exception:
                logger.exception("Unable to ledger validation storage failure")
            raise ResultIntakeError("Result persistence unavailable", 503) from exc
        return result, False


def qualifies_as_external(result: ValidationResult, ledger=None, *, entries=None) -> bool:
    """Conservative admission to evidence metrics. This is not fact checking."""
    try:
        if result.provenance_status != "operator_attested" or not result.raw_evidence_refs or not result.measured_outcomes:
            return False
        if not _provenance_admitted(result):
            return False
        if result.evidence_tier not in ALLOWED_EVIDENCE_TIERS or result.result_classification not in ALLOWED_RESULT_CLASSIFICATIONS:
            return False
        if isinstance(result.evidence_quality, bool) or not isinstance(result.evidence_quality, (int, float)) or not math.isfinite(result.evidence_quality) or not 0 < result.evidence_quality <= 1:
            return False
        if result.evidence_tier == "payment" and not _payment_admitted(result):
            return False
        parse_window(result.observation_window_start, result.observation_window_end)
        if not result.record_hash or result.record_hash != result_hash(result):
            return False
        ledger = ledger or get_ledger()
        if entries is None:
            if ledger.verify_chain()[0] is not True:
                return False
            entries = ledger.entries()
        if not _operator_attested(result.operator_attestation_receipt, result.intake_hash, result.recorded_by, entries):
            return False
        return any(e.get("event") == "validation_result_recorded"
                   and (e.get("payload") or {}).get("id") == result.id
                   and (e.get("payload") or {}).get("record_hash") == result.record_hash
                   for e in entries)
    except Exception:
        logger.exception("External evidence could not be verified")
        return False
