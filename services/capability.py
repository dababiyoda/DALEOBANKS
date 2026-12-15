"""Human-approved exact authority with durable, atomic issue/use/revocation.

Incomplete legacy approvals and grants deliberately fail closed. Every execution
parameter is checked against the immutable approved scope at the last mile.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, UTC
from decimal import Decimal
from typing import Any, Dict, List, Optional

from db.models import ApprovalRequest, CapabilityGrant
from services.authority_state import authority_transaction, stored_scope
from services.execution_scope import ExecutionScope, finite_cost, payload_hash
from services.ledger import DecisionLedger, get_ledger, get_kill_switch
from services.logging_utils import get_logger

logger = get_logger(__name__)


class CapabilityError(PermissionError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def approval_digest(approval: Any) -> str:
    return payload_hash({"kind": approval.kind, "summary": approval.summary,
                         "payload": approval.payload or {}})


def default_ttl_hours() -> int:
    try:
        return max(1, min(72, int(os.getenv("CAPABILITY_TTL_HOURS", "72"))))
    except ValueError:
        return 72


def scope_for_grant(grant: CapabilityGrant) -> ExecutionScope:
    return ExecutionScope.model_validate({
        "action_type": grant.action_type, "resource_type": grant.resource_type,
        "resource": grant.resource, "platform": grant.platform,
        "account_lane_id": grant.account_lane_id, "account_id": grant.account_id,
        "target": grant.target, "payload_sha256": grant.payload_sha256,
        "maximum_uses": grant.maximum_uses, "max_cost": grant.max_cost,
        "currency": grant.currency, "valid_from": grant.not_before.isoformat(),
        "expires_at": grant.expires_at.isoformat(), "trace_id": grant.trace_id,
    })


class CapabilityService:
    def __init__(self, ledger: Optional[DecisionLedger] = None) -> None:
        self._ledger = ledger

    @property
    def ledger(self) -> DecisionLedger:
        return self._ledger or get_ledger()

    def _deny(self, grant_id: str, reason: str):
        if reason in {"ledger_state_unreadable", "ledger_chain_broken", "constitutional_violation",
                      "safety_state_unreadable", "authority_state_unavailable", "consumption_state_unverifiable",
                      "persisted_scope_tampered", "grant_scope_tampered", "grant_lineage_tampered",
                      "human_decision_receipt_missing", "grant_issuance_receipt_missing"}:
            try:
                get_kill_switch().set_armed(False, reason=reason)
            except Exception:
                # KillSwitch disarms before its receipt; failure cannot re-arm.
                logger.exception("Safety disarm receipt unavailable")
        self._reject(grant_id, reason)
        raise CapabilityError(reason)

    def _reject(self, grant_id: str, reason: str) -> None:
        try:
            self.ledger.record("capability_rejected", {"id": grant_id, "reason": reason})
        except Exception:
            # Logging cannot restore authority when the durable ledger fails.
            logger.exception("Capability refusal could not be ledgered: %s", reason)
        logger.warning("Capability rejected: %s (%s)", grant_id, reason)

    def _integrity(self, grant_id: str) -> None:
        try:
            chain_ok, _ = self.ledger.verify_chain()
            violations = self.ledger.replay("constitutional_violation")
            if not isinstance(violations, list):
                raise ValueError("constitutional state is not readable")
        except Exception:
            logger.exception("Authority ledger unreadable")
            self._deny(grant_id, "ledger_state_unreadable")
        if chain_ok is not True:
            self._deny(grant_id, "ledger_chain_broken")
        if violations:
            self._deny(grant_id, "constitutional_violation")

    def mint_from_approval(
        self, session: Any, approval_request_id: str, action_type: str,
        exact_action: str, resource: str, *, approver_identity: str = "admin",
        requester_identity: str = "daleobanks", account_lane_id: str = "",
        named_targets: Optional[List[str]] = None, max_cost: float = 0.0,
        maximum_uses: int = 1, ttl_hours: Optional[int] = None,
        evidence_refs: Optional[List[str]] = None, rollback_note: str = "",
        trace_id: str = "", metadata: Optional[Dict[str, Any]] = None,
        platform: str = "", resource_type: str = "", account_id: str = "",
        target: str = "", payload_sha256: str = "", currency: str = "",
    ) -> CapabilityGrant:
        self._integrity("unminted")
        approval = session.query(ApprovalRequest).filter(lambda a: a.id == approval_request_id).first()
        if approval is None or approval.status not in {"approved", "edited"}:
            self._deny("unminted", "approval_not_approved")
        if not approval.approved_digest or not approval.decided_by:
            self._deny("unminted", "approval_digest_missing")
        if approval_digest(approval) != approval.approved_digest:
            self._deny("unminted", "approval_altered_after_decision")
        decisions = self.ledger.replay("approval_digest_fixed")
        if not any(e["payload"].get("id") == approval.id
                   and e["payload"].get("digest") == approval.approved_digest
                   and e["payload"].get("operator") == approval.decided_by for e in decisions):
            self._deny("unminted", "human_decision_receipt_missing")
        if approval.expires_at is None or approval.expires_at <= _now():
            self._deny("unminted", "approval_expired")
        if approval.decided_by != approver_identity:
            self._deny("unminted", "operator_mismatch")
        try:
            approved = ExecutionScope.model_validate((approval.payload or {}).get("execution_scope"))
            cost = finite_cost(max_cost)
        except Exception:
            self._deny("unminted", "approval_scope_incomplete_or_invalid")
        if approved.end <= _now():
            self._deny("unminted", "approval_expired")
        exact = {"action_type": action_type, "resource": resource}
        optional = {"platform": platform, "resource_type": resource_type,
                    "account_lane_id": account_lane_id, "account_id": account_id,
                    "target": target, "payload_sha256": payload_sha256,
                    "currency": currency, "trace_id": trace_id}
        exact.update({k: v for k, v in optional.items() if v})
        for field, value in exact.items():
            if value != getattr(approved, field):
                self._deny("unminted", field + "_outside_approved_intent")
        if named_targets and named_targets != [approved.target]:
            self._deny("unminted", "target_outside_approved_intent")
        if type(maximum_uses) is not int or not 1 <= maximum_uses <= approved.maximum_uses:
            self._deny("unminted", "uses_above_approved_intent")
        if cost > approved.max_cost:
            self._deny("unminted", "cost_above_approved_intent")
        expiry = min(approved.end, approval.expires_at)
        if ttl_hours is not None:
            if type(ttl_hours) is not int or ttl_hours <= 0:
                self._deny("unminted", "invalid_ttl")
            expiry = min(expiry, _now() + timedelta(hours=ttl_hours))
        issued = ExecutionScope.model_validate({**approved.model_dump(), "maximum_uses": maximum_uses,
                                                "max_cost": cost, "expires_at": expiry.isoformat()})
        try:
            with authority_transaction(self.ledger.path) as db:
                old = db.execute("SELECT * FROM grants WHERE approval_id=?", (approval.id,)).fetchone()
                if old:
                    existing = session.query(CapabilityGrant).filter(lambda g: g.id == old["id"]).first()
                    if existing is None or old["scope_digest"] != issued.digest:
                        self._deny("unminted", "approval_already_minted")
                    existing.uses_consumed, existing.status = old["uses"], old["status"]
                    self.ledger.record("capability_issue_replayed", {"id": existing.id, "approval_request_id": approval.id})
                    return existing
                grant = CapabilityGrant(
                    requester_identity=requester_identity, approver_identity=approval.decided_by,
                    approval_request_id=approval.id, approval_digest=approval.approved_digest,
                    action_type=issued.action_type, exact_action=exact_action, resource=issued.resource,
                    resource_type=issued.resource_type, platform=issued.platform,
                    account_lane_id=issued.account_lane_id, account_id=issued.account_id,
                    target=issued.target, named_targets=[issued.target], payload_sha256=issued.payload_sha256,
                    scope_digest=issued.digest, max_cost=issued.max_cost, currency=issued.currency,
                    maximum_uses=issued.maximum_uses, not_before=issued.start, expires_at=issued.end,
                    trace_id=issued.trace_id, evidence_refs=list(evidence_refs or []),
                    rollback_note=rollback_note, metadata=metadata or {},
                )
                db.execute("INSERT INTO grants(id,approval_id,scope,scope_digest,operator,approval_digest) VALUES(?,?,?,?,?,?)",
                           (grant.id, approval.id, json.dumps(issued.model_dump(), sort_keys=True), issued.digest,
                            approval.decided_by, approval.approved_digest))
                self.ledger.record("capability_granted", {
                    "id": grant.id, "approval_request_id": approval.id, "action_type": action_type,
                    "resource": resource, "scope_digest": issued.digest, "operator": approval.decided_by,
                    "maximum_uses": maximum_uses, "expires_at": expiry.isoformat(), "trace_id": issued.trace_id,
                })
            session.add(grant)
            session.commit()
            return grant
        except CapabilityError:
            raise
        except Exception:
            logger.exception("Capability issue state unavailable")
            self._deny("unminted", "authority_state_unavailable")

    def _safety(self, grant_id: str) -> None:
        self._integrity(grant_id)
        try:
            if get_kill_switch().armed is not True:
                self._deny(grant_id, "disarmed")
            import runner
            paused = runner.crisis_service.is_paused()
            if type(paused) is not bool:
                raise ValueError("nonboolean crisis state")
        except CapabilityError:
            raise
        except Exception:
            logger.exception("Authority safety state unreadable")
            self._deny(grant_id, "safety_state_unreadable")
        if paused:
            self._deny(grant_id, "crisis_paused")

    def validate_and_consume(
        self, session: Any, grant_id: str, action_type: str, resource: str, *,
        target: Optional[str] = None, cost: float = 0.0, platform: str = "",
        account_lane_id: str = "", account_id: str = "", payload_sha256: str = "",
        currency: str = "USD", trace_id: str = "", resource_type: str = "",
    ) -> CapabilityGrant:
        self._safety(grant_id)
        try:
            cost = finite_cost(cost)
            with authority_transaction(self.ledger.path) as db:
                self._safety(grant_id)
                row = db.execute("SELECT * FROM grants WHERE id=?", (grant_id,)).fetchone()
                grant = session.query(CapabilityGrant).filter(lambda g: g.id == grant_id).first()
                if row is None or grant is None:
                    self._deny(grant_id, "unknown_or_legacy_grant")
                if row["status"] == "revoked" or grant.revocation_status != "active":
                    self._deny(grant_id, "revoked")
                scope = stored_scope(row)
                if scope.digest != row["scope_digest"]:
                    self._deny(grant_id, "persisted_scope_tampered")
                if scope_for_grant(grant).digest != row["scope_digest"] or grant.scope_digest != row["scope_digest"]:
                    self._deny(grant_id, "grant_scope_tampered")
                if (grant.approval_request_id != row["approval_id"] or grant.approval_digest != row["approval_digest"]
                        or grant.approver_identity != row["operator"]):
                    self._deny(grant_id, "grant_lineage_tampered")
                approval = session.query(ApprovalRequest).filter(lambda a: a.id == row["approval_id"]).first()
                if (approval is None or approval.status not in {"approved", "edited"}
                        or approval_digest(approval) != row["approval_digest"]):
                    self._deny(grant_id, "source_approval_unverifiable")
                events = self.ledger.entries()
                decisions = [e["payload"] for e in events if e["event"] == "approval_digest_fixed"]
                if not any(e.get("id") == row["approval_id"] and e.get("digest") == row["approval_digest"]
                           and e.get("operator") == row["operator"] for e in decisions):
                    self._deny(grant_id, "human_decision_receipt_missing")
                issues = [e["payload"] for e in events if e["event"] == "capability_granted"
                          and e["payload"].get("id") == grant_id]
                if (len(issues) != 1 or issues[0].get("scope_digest") != scope.digest
                        or issues[0].get("approval_request_id") != row["approval_id"]
                        or issues[0].get("operator") != row["operator"]):
                    self._deny(grant_id, "grant_issuance_receipt_missing")
                if any(e["event"] == "capability_revoked" and e["payload"].get("id") == grant_id for e in events):
                    self._deny(grant_id, "revoked")
                now = _now()
                if now < scope.start:
                    self._deny(grant_id, "not_yet_valid")
                if now >= scope.end:
                    self._deny(grant_id, "expired")
                if row["status"] != "active" or row["uses"] >= scope.maximum_uses:
                    self._deny(grant_id, "exhausted")
                actual = {"action_type": action_type, "resource": resource, "resource_type": resource_type,
                          "platform": platform, "account_lane_id": account_lane_id, "account_id": account_id,
                          "target": target, "payload_sha256": payload_sha256, "currency": currency, "trace_id": trace_id}
                for field, value in actual.items():
                    if value != getattr(scope, field):
                        self._deny(grant_id, field + "_mismatch")
                records = [e["payload"] for e in events if e["event"] == "capability_consumed"
                           and e["payload"].get("id") == grant_id]
                spent = Decimal("0")
                for number, record in enumerate(records, start=1):
                    if (record.get("use") != number or record.get("scope_digest") != scope.digest
                            or record.get("currency") != scope.currency):
                        self._deny(grant_id, "consumption_state_unverifiable")
                    spent += Decimal(str(finite_cost(record.get("cost"))))
                if len(records) != row["uses"] or spent != Decimal(row["spent"]):
                    self._deny(grant_id, "consumption_state_unverifiable")
                total = spent + Decimal(str(cost))
                if total > Decimal(str(scope.max_cost)):
                    self._deny(grant_id, "cost_exceeded")
                # SQLite acquisition and validation may wait; stale clearance
                # is never authority for the final consume operation.
                self._safety(grant_id)
                use = row["uses"] + 1
                state = "exhausted" if use == scope.maximum_uses else "active"
                db.execute("UPDATE grants SET uses=?,spent=?,status=? WHERE id=?", (use, str(total), state, grant_id))
                self.ledger.record("capability_consumed", {
                    "id": grant.id, "approval_request_id": grant.approval_request_id,
                    "action_type": action_type, "resource": resource, "use": use,
                    "of": scope.maximum_uses, "scope_digest": scope.digest,
                    "trace_id": scope.trace_id, "cost": cost, "currency": currency,
                })
            grant.uses_consumed, grant.status = use, state
            session.commit()
            return grant
        except CapabilityError:
            raise
        except Exception:
            logger.exception("Capability consumption state unavailable")
            self._deny(grant_id, "authority_state_unavailable")

    def revoke(self, session: Any, grant_id: str, *, revoked_by: str = "admin", reason: str = "") -> CapabilityGrant:
        try:
            with authority_transaction(self.ledger.path) as db:
                row = db.execute("SELECT * FROM grants WHERE id=?", (grant_id,)).fetchone()
                grant = session.query(CapabilityGrant).filter(lambda g: g.id == grant_id).first()
                if row is None or grant is None:
                    self._deny(grant_id, "unknown_or_legacy_grant")
                if row["status"] == "revoked":
                    return grant
                now = _now()
                db.execute("UPDATE grants SET status='revoked',revoked_at=?,revocation_reason=? WHERE id=?",
                           (now.isoformat(), reason, grant_id))
            # Revocation is durable before logging. Ledger outage cannot revive it.
            grant.revocation_status = grant.status = "revoked"
            grant.revoked_at, grant.revoked_by, grant.revocation_reason = now, revoked_by, reason
            session.commit()
            self.ledger.record("capability_revoked", {"id": grant.id, "by": revoked_by,
                                                       "reason": reason, "trace_id": grant.trace_id})
            return grant
        except CapabilityError:
            raise
        except Exception:
            logger.exception("Capability revocation state unavailable")
            self._deny(grant_id, "authority_state_unavailable")


_SHARED: Optional[CapabilityService] = None


def get_capability_service() -> CapabilityService:
    global _SHARED
    if _SHARED is None:
        _SHARED = CapabilityService()
    return _SHARED


def set_capability_service(service: Optional[CapabilityService]) -> None:
    global _SHARED
    _SHARED = service
