"""Synthetic human approvals with complete, immutable execution intent."""
from datetime import datetime, timedelta, UTC
from db.models import AccountLane
from db.session import get_db_session
from services.capability import get_capability_service
from services.execution_scope import payload_hash
from services.ledger import get_kill_switch, get_ledger
from services.operator_line import OperatorLine


def make_scope(resource="draft-1", *, action_type="publish_post", resource_type="media_draft",
               platform="x", target="test-account", payload=None, uses=1, max_cost=0.0,
               account_id="test-account", lane="test-lane", trace_id="test-trace", **changes):
    now = datetime.now(UTC)
    scope = {"action_type": action_type, "resource_type": resource_type, "resource": resource,
             "platform": platform, "account_lane_id": lane, "account_id": account_id,
             "target": target, "payload_sha256": payload_hash(payload or {}),
             "maximum_uses": uses, "max_cost": float(max_cost), "currency": "USD",
             "valid_from": (now-timedelta(minutes=1)).isoformat(),
             "expires_at": (now+timedelta(hours=1)).isoformat(), "trace_id": trace_id}
    scope.update(changes)
    return scope


_SYNTHETIC_ATTESTATION = object()


def synthetic_cost_attestation(scope):
    return {"schema_version": "provider-cost.v1", "platform": scope["platform"],
            "action_type": scope["action_type"], "account_id": scope["account_id"],
            "currency": scope["currency"], "incremental_cost_ceiling": 0.0,
            "pricing_reference": "synthetic://offline-fake-api-no-billing",
            "valid_until": scope["expires_at"]}


def approve_scope(session, line, scope, *, payload=None, summary="One synthetic bounded act",
                  cost_attestation=_SYNTHETIC_ATTESTATION):
    value = synthetic_cost_attestation(scope) if cost_attestation is _SYNTHETIC_ATTESTATION else cost_attestation
    body = {"execution_scope": scope, "execution_payload": payload or {}}
    if value is not None:
        body["cost_attestation"] = value
    request = line.request_approval(session, kind=scope["action_type"], summary=summary,
                                    payload=body)
    assert line.handle_command(session, f"YES {request.code}", operator_identity="admin")["ok"]
    return request


def execution_kwargs(grant):
    return {"target": grant.target, "resource_type": grant.resource_type,
            "platform": grant.platform, "account_lane_id": grant.account_lane_id,
            "account_id": grant.account_id, "payload_sha256": grant.payload_sha256,
            "currency": grant.currency, "trace_id": grant.trace_id}


def mint_scoped(service, session, line, scope, *, payload=None, metadata=None,
                cost_attestation=_SYNTHETIC_ATTESTATION):
    request = approve_scope(session, line, scope, payload=payload, cost_attestation=cost_attestation)
    return service.mint_from_approval(session, request.id, scope["action_type"],
                                      "One synthetic bounded act", scope["resource"],
                                      maximum_uses=scope["maximum_uses"], max_cost=scope["max_cost"],
                                      metadata=metadata)


def _lane(session, platform):
    if not session.query(AccountLane).filter(lambda lane: lane.id == "test-lane").first():
        session.add(AccountLane(id="test-lane", name="Synthetic test brand", platform=platform,
                                identity_type="brand_account", active=True))
        session.commit()


def mint_publish_grant(platform: str, content: str, *, draft_id: str = "draft-1", uses: int = 1,
                       bind_content: bool = True, kind="post", in_reply_to=None, quote_to=None,
                       media_ids=None):
    from services.publish_authority import publish_payload
    payload = publish_payload(content, kind=kind, in_reply_to=in_reply_to, quote_to=quote_to, media_ids=media_ids)
    scope = make_scope(draft_id, platform=platform, payload=payload, uses=uses,
                        target=in_reply_to or quote_to or "test-account")
    if not bind_content:
        scope["payload_sha256"] = ""
    line = OperatorLine(ledger=get_ledger(), kill_switch=get_kill_switch())
    with get_db_session() as session:
        _lane(session, platform)
        return mint_scoped(get_capability_service(), session, line, scope, payload=payload)


def grant_metadata(grant, draft_id: str = "draft-1", **extra):
    return {"capability_grant_id": grant.id, "draft_id": draft_id,
            "account_lane": grant.account_lane_id, "account_lane_id": grant.account_lane_id,
            "account_id": grant.account_id, "trace_id": grant.trace_id, **extra}


def mint_write_grant(family: str, resource: str, *, content: str = "", uses: int = 1):
    payload = {"action": family, "target": resource, "text": content}
    scope = make_scope(resource, action_type=f"write.{family}", payload=payload, uses=uses,
                        resource_type="user" if family in {"follow", "send_dm"} else "tweet", target=resource)
    line = OperatorLine(ledger=get_ledger(), kill_switch=get_kill_switch())
    with get_db_session() as session:
        _lane(session, "x")
        return mint_scoped(get_capability_service(), session, line, scope, payload=payload)
