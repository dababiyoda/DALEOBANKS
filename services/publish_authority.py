"""Exact scope validation immediately before each supported external write.

LIVE and credentials provide readiness, never permission. Every call consumes a
specific durable grant for its complete payload and authenticated account. No
legacy text-only or platform-only approval can satisfy this boundary.
"""
from __future__ import annotations

import hashlib
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from typing import Any

from services.execution_scope import payload_hash

PUBLISH_ACTION = "publish_post"


def content_sha256(content: str) -> str:
    """Legacy diagnostic fingerprint; never sufficient execution authority."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def publish_payload(content: str, *, kind: str = "post", in_reply_to: str | None = None,
                    quote_to: str | None = None, media_ids: list[str] | None = None) -> dict:
    if kind not in {"post", "reply", "quote"} or not isinstance(content, str) or not content.strip():
        raise ValueError("publication kind or content is invalid")
    if kind == "reply" and (not in_reply_to or quote_to):
        raise ValueError("reply requires exactly one reply target")
    if kind == "quote" and (not quote_to or in_reply_to):
        raise ValueError("quote requires exactly one quote target")
    if kind == "post" and (in_reply_to or quote_to):
        raise ValueError("top-level post cannot contain a reply or quote target")
    if media_ids is not None and not isinstance(media_ids, list):
        raise ValueError("publication media IDs must be a list")
    media = [] if media_ids is None else list(media_ids)
    if (not all(isinstance(value, str) and value for value in media)
            or len(media) > 4 or len(set(media)) != len(media)):
        raise ValueError("invalid publication media IDs")
    return {"text": content, "kind": kind, "in_reply_to": in_reply_to,
            "quote_to": quote_to, "media_ids": media}


def action_payload(family: str, target: str, content: str = "") -> dict:
    return {"action": family, "target": target, "text": content}


@dataclass(frozen=True)
class PublishDecision:
    allowed: bool
    reason: str
    grant_id: str = ""
    scope_digest: str = ""
    consumed_use: int = 0


def authorize_write(
    *, action_type: str, resource: str, target: str, payload: Any = None,
    grant_id: str = "", platform: str = "", account_lane_id: str = "",
    account_id: str = "", trace_id: str = "", resource_type: str = "",
    cost: float = 0.0, currency: str = "USD", content: str = "",
) -> PublishDecision:
    """Consume exactly once after readiness, before invoking a raw transport.

    ``content`` remains a compatibility argument, but never substitutes for the
    complete payload. Missing exact scope rejects; reading an approved grant
    does not supply missing execution parameters on the caller's behalf.
    """
    from db.models import AccountLane, ApprovalRequest, CapabilityGrant
    from db.session import get_db_session
    from services.capability import CapabilityError, approval_digest, get_capability_service, scope_for_grant
    from services.decision_supersession import publication_block
    from services.provider_cost import validate_zero_cost_attestation
    from services.ledger import get_rate_governor
    from services.logging_utils import get_logger
    from services.venture_protocol import ALLOWED_IDENTITY_TYPES

    logger = get_logger(__name__)
    service = get_capability_service()
    reason = ""
    if not grant_id or not resource:
        reason = "no_capability_grant"
    else:
        # A decision supersession may have withdrawn this draft; checked before any grant use is spent.
        blocked = publication_block(resource)
        if blocked:
            reason = blocked
        elif (payload is None or not all((platform, account_lane_id, account_id,
                                          target, trace_id, resource_type))):
            reason = "incomplete_execution_scope"
    if reason:
        service._reject(grant_id, reason)
        return PublishDecision(False, reason, grant_id)
    try:
        fingerprint = payload_hash(payload)
        service._safety(grant_id)
        if any(e["payload"].get("capability_grant_id") == grant_id
               and e["payload"].get("outcome") == "unknown"
               for e in service.ledger.replay("external_execution_result")):
            service._reject(grant_id, "unresolved_external_outcome")
            return PublishDecision(False, "unresolved_external_outcome", grant_id)
        with get_db_session() as session:
            lane = session.query(AccountLane).filter(lambda row: row.id == account_lane_id).first()
            if (lane is None or lane.active is not True or lane.platform != platform
                    or lane.identity_type not in ALLOWED_IDENTITY_TYPES):
                service._reject(grant_id, "authentic_account_lane_unavailable")
                return PublishDecision(False, "authentic_account_lane_unavailable", grant_id)
            grant = session.query(CapabilityGrant).filter(lambda g: g.id == grant_id).first()
            approval = (session.query(ApprovalRequest).filter(lambda a: a.id == grant.approval_request_id).first()
                        if grant else None)
            try:
                if (approval is None or approval_digest(approval) != grant.approval_digest
                        or approval.approved_digest != grant.approval_digest):
                    raise ValueError("source_approval_unverifiable")
                validate_zero_cost_attestation(approval, scope_for_grant(grant))
            except (ValueError, TypeError) as exc:
                reason = str(exc)
                service._reject(grant_id, reason)
                return PublishDecision(False, reason, grant_id)
            if not get_rate_governor().allow(platform):
                service._reject(grant_id, "rate_governor")
                return PublishDecision(False, "rate_governor", grant_id)
            grant = service.validate_and_consume(
                session, grant_id, action_type, resource, target=target, cost=cost,
                platform=platform, account_lane_id=account_lane_id, account_id=account_id,
                payload_sha256=fingerprint, currency=currency, trace_id=trace_id,
                resource_type=resource_type,
            )
    except CapabilityError as exc:
        return PublishDecision(False, f"capability_rejected: {exc}", grant_id)
    except Exception:
        logger.exception("External authority state unavailable")
        service._reject(grant_id, "execution_state_unavailable")
        return PublishDecision(False, "execution_state_unavailable", grant_id)
    return PublishDecision(True, "granted", grant_id, grant.scope_digest, grant.uses_consumed)


def _check_prepared_locked(decision: PublishDecision, db) -> bool:
    """Recheck the exact reservation after its receipt, without spending again.

    A one-use grant is normally exhausted here. Revocation, a draft withdrawn
    since authorization, later scope changes, a different consumed use, a broken ledger or unreadable safety block the raw
    call. Once the platform has accepted a call, revocation cannot unsend it.
    """
    from config import get_config
    from db.models import AccountLane, ApprovalRequest, CapabilityGrant
    from db.session import get_db_session
    from services.authority_state import stored_scope
    from services.capability import approval_digest, get_capability_service, scope_for_grant
    from services.decision_supersession import publication_block
    from services.execution_scope import finite_cost
    from services.ledger import get_kill_switch
    from services.logging_utils import get_logger
    from services.provider_cost import validate_zero_cost_attestation
    from services.venture_protocol import ALLOWED_IDENTITY_TYPES
    from decimal import Decimal

    service = get_capability_service()
    try:
        if not decision.allowed or get_config().LIVE is not True or get_kill_switch().armed is not True:
            return False
        import runner
        if runner.crisis_service.is_paused() is not False:
            return False
        service._integrity(decision.grant_id)
        service._safety(decision.grant_id)
        row = db.execute("SELECT * FROM grants WHERE id=?", (decision.grant_id,)).fetchone()
        if (row is None or row["status"] not in {"active", "exhausted"}
                or row["revoked_at"] is not None
                or row["scope_digest"] != decision.scope_digest
                or row["uses"] != decision.consumed_use):
            return False
        scope = stored_scope(row)
        if scope.digest != decision.scope_digest:
            return False
        from datetime import datetime, UTC
        if datetime.now(UTC) >= scope.end:
            return False
        # A valid-looking empty/replaced ledger cannot preserve authority.
        # Reconcile the exact reservation with durable human/issue/use
        # receipts again after preparation; no new use is granted here.
        events = service.ledger.entries()
        if any(e["event"] == "external_execution_result"
               and e["payload"].get("capability_grant_id") == decision.grant_id
               and e["payload"].get("outcome") == "unknown" for e in events):
            return False
        if any(e["event"] == "capability_revoked" and e["payload"].get("id") == decision.grant_id
               for e in events):
            return False
        decisions = [e["payload"] for e in events if e["event"] == "approval_digest_fixed"]
        if not any(e.get("id") == row["approval_id"] and e.get("digest") == row["approval_digest"]
                   and e.get("operator") == row["operator"] for e in decisions):
            return False
        issues = [e["payload"] for e in events if e["event"] == "capability_granted"
                  and e["payload"].get("id") == decision.grant_id]
        if (len(issues) != 1 or issues[0].get("scope_digest") != decision.scope_digest
                or issues[0].get("approval_request_id") != row["approval_id"]
                or issues[0].get("operator") != row["operator"]):
            return False
        records = [e["payload"] for e in events if e["event"] == "capability_consumed"
                   and e["payload"].get("id") == decision.grant_id]
        spent = Decimal("0")
        for number, record in enumerate(records, start=1):
            if (record.get("use") != number or record.get("scope_digest") != scope.digest
                    or record.get("currency") != scope.currency):
                return False
            spent += Decimal(str(finite_cost(record.get("cost"))))
        if len(records) != decision.consumed_use or spent != Decimal(row["spent"]):
            return False
        with get_db_session() as session:
            lane = session.query(AccountLane).filter(lambda a: a.id == scope.account_lane_id).first()
            if (lane is None or lane.active is not True or lane.platform != scope.platform
                    or lane.identity_type not in ALLOWED_IDENTITY_TYPES):
                return False
            grant = session.query(CapabilityGrant).filter(lambda g: g.id == decision.grant_id).first()
            if (grant is None or grant.revocation_status != "active"
                    or scope_for_grant(grant).digest != decision.scope_digest):
                return False
            approval = session.query(ApprovalRequest).filter(lambda a: a.id == row["approval_id"]).first()
            if (approval is None or approval.status not in {"approved", "edited"}
                    or approval.decided_by != row["operator"]
                    or approval_digest(approval) != row["approval_digest"]):
                return False
            validate_zero_cost_attestation(approval, scope)
        service._safety(decision.grant_id)
        if get_config().LIVE is not True or datetime.now(UTC) >= scope.end:
            return False
        # Last, so nothing but the raw call follows it. A withdrawal applied later is
        # acknowledged only after this reservation ends (decision_supersession.serve_stdin).
        return publication_block(scope.resource) is None
    except Exception:
        get_logger(__name__).exception("Prepared authority recheck failed closed")
        return False


@contextmanager
def prepared_authority(decision: PublishDecision):
    """Linearize revocation against one transport attempt.

    The same SQLite transaction used by revocation stays held until the raw
    callback finishes or raises. A revoke that commits first prevents dispatch;
    one ordered after this reservation waits behind an already-started attempt.
    This is not an atomic transaction with the external platform.
    """
    from services.authority_state import authority_transaction
    from services.capability import get_capability_service
    from services.logging_utils import get_logger
    with ExitStack() as stack:
        try:
            db = stack.enter_context(authority_transaction(get_capability_service().ledger.path))
        except Exception:
            get_logger(__name__).exception("Execution reservation unavailable")
            yield False
            return
        yield _check_prepared_locked(decision, db)


def recheck_prepared(decision: PublishDecision) -> bool:
    """Read-only diagnostic; execution must retain prepared_authority's context."""
    with prepared_authority(decision) as allowed:
        return allowed


def authorize_publish(*, platform: str, kind: str, content: str, metadata: dict | None,
                      account_id: str = "", in_reply_to: str | None = None,
                      quote_to: str | None = None) -> PublishDecision:
    meta = metadata or {}
    try:
        payload = publish_payload(content, kind=kind, in_reply_to=in_reply_to,
                                  quote_to=quote_to, media_ids=meta.get("media_ids"))
    except (ValueError, TypeError):
        return PublishDecision(False, "invalid_publication_payload", meta.get("capability_grant_id", ""))
    return authorize_write(
        action_type=PUBLISH_ACTION, resource=meta.get("draft_id", ""), resource_type="media_draft",
        target=in_reply_to or quote_to or account_id, payload=payload, platform=platform,
        account_lane_id=meta.get("account_lane_id", ""), account_id=account_id,
        trace_id=meta.get("trace_id", ""), grant_id=meta.get("capability_grant_id", ""),
    )
