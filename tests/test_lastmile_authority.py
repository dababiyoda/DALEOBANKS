"""Last-mile refusals across every real write class, using inert fake APIs."""
import asyncio
import hashlib
import json
from datetime import datetime, timedelta, UTC
from types import SimpleNamespace

import pytest

from config import get_config
from db.models import AccountLane
from db.session import get_db_session, init_db
from services.capability import get_capability_service
from services.ledger import DecisionLedger, KillSwitch, RateGovernor, reset_shared_instances, set_shared_instances
from services.publish_authority import publish_payload
from services.x_client import XClient
from tests.grant_helpers import make_scope, mint_publish_grant, mint_scoped, mint_write_grant

FAMILIES = ["post", "reply", "quote", "upload_media", "like", "unlike", "repost", "follow", "send_dm"]


class RawAPI:
    def __init__(self):
        self.calls = []
        self.fail = False

    def result(self, kind, payload):
        self.calls.append((kind, payload))
        if self.fail:
            raise RuntimeError("remote acknowledgment lost")
        return {"like": {"liked": True}, "unlike": {"liked": False},
                "repost": {"retweeted": True}, "follow": {"following": True},
                "send_dm": {"dm_event_id": "remote-dm-1"}}.get(kind, {"ok": True})

    def create_tweet(self, **payload):
        self.result("create_tweet", payload)
        return SimpleNamespace(data={"id": "remote-post-1"})

    def media_upload(self, filename, file, media_category):
        self.result("upload_media", {"filename": filename, "bytes": file.read(), "category": media_category})
        return SimpleNamespace(media_id_string="remote-media-1")

    def like(self, target): return self.result("like", target)
    def unlike(self, target): return self.result("unlike", target)
    def retweet(self, target): return self.result("repost", target)
    def follow_user(self, target): return self.result("follow", target)
    def send_direct_message(self, recipient_id, text): return self.result("send_dm", (recipient_id, text))


@pytest.fixture
def boundary(tmp_path, monkeypatch):
    init_db()
    config = get_config()
    for field in ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET", "X_BEARER_TOKEN"):
        monkeypatch.setattr(config, field, "")
    for field in ("LIVE", "ENABLE_LIKES", "ENABLE_REPOSTS", "ENABLE_FOLLOWS", "ENABLE_DMS", "ENABLE_MEDIA"):
        monkeypatch.setattr(config, field, True)
    ledger = DecisionLedger(str(tmp_path / "lastmile.jsonl"))
    set_shared_instances(ledger=ledger, kill_switch=KillSwitch(ledger),
                         governor=RateGovernor(max_actions=1000))
    import runner
    monkeypatch.setattr(runner.crisis_service, "is_paused", lambda: False)
    client = XClient()
    client.self_id = "test-account"
    client._transport = RawAPI()
    media = tmp_path / "image.png"
    media.write_bytes(b"synthetic image bytes")
    yield client, ledger, media
    reset_shared_instances()


def issue(family, boundary):
    client, ledger, media = boundary
    if family in {"post", "reply", "quote"}:
        return mint_publish_grant("x", "approved content", kind=family,
            in_reply_to="tweet-1" if family == "reply" else None,
            quote_to="tweet-1" if family == "quote" else None)
    if family != "upload_media":
        return mint_write_grant(family, "target-1", content="approved message" if family == "send_dm" else "")
    from services.operator_line import OperatorLine
    payload = {"action": "upload_media", "media_sha256": hashlib.sha256(media.read_bytes()).hexdigest(),
               "media_type": "image", "media_category": "tweet_image", "bytes": media.stat().st_size}
    scope = make_scope(str(media.resolve()), action_type="write.upload_media", resource_type="media_file", payload=payload)
    with get_db_session() as session:
        session.add(AccountLane(id="test-lane", platform="x", active=True))
        return mint_scoped(get_capability_service(), session, OperatorLine(ledger=ledger), scope, payload=payload)


async def invoke(family, boundary, grant=None, **changes):
    client, _, media = boundary
    kwargs = {"capability_grant_id": grant.id if grant else "", "account_lane_id": "test-lane", "trace_id": "test-trace"}
    kwargs.update(changes)
    if family in {"post", "reply", "quote"}:
        return await client.create_tweet("approved content", kind=family, draft_id="draft-1",
            in_reply_to="tweet-1" if family == "reply" else None,
            quote_tweet_id="tweet-1" if family == "quote" else None, **kwargs)
    if family == "upload_media":
        return await client.upload_media(str(media), **kwargs)
    if family == "send_dm":
        return await client.send_dm("target-1", "approved message", **kwargs)
    return await getattr(client, family)("target-1", **kwargs)


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("state", ["no_grant", "invalid", "revoked", "expired", "LIVE_false", "crisis", "broken_ledger"])
async def test_every_write_class_fails_closed(boundary, monkeypatch, family, state):
    client, ledger, _ = boundary
    grant = None if state == "no_grant" else issue(family, boundary)
    if state == "invalid":
        grant = SimpleNamespace(id="forged")
    if state == "revoked":
        with get_db_session() as session:
            get_capability_service().revoke(session, grant.id, reason="operator cancelled")
    if state == "expired":
        import services.capability as capability
        monkeypatch.setattr(capability, "_now", lambda: datetime.now(UTC) + timedelta(hours=3))
    if state == "LIVE_false":
        monkeypatch.setattr(get_config(), "LIVE", False)
    if state == "crisis":
        import runner
        monkeypatch.setattr(runner.crisis_service, "is_paused", lambda: True)
    if state == "broken_ledger":
        rows = ledger.entries()
        rows[0]["hash"] = "0" * 64
        from pathlib import Path
        Path(ledger.path).write_text("\n".join(json.dumps(row) for row in rows) + "\n")
    await invoke(family, boundary, grant)
    assert client._transport.calls == []
    assert not any(row["payload"].get("outcome") == "succeeded" for row in ledger.replay("external_execution_result"))


@pytest.mark.parametrize("family", FAMILIES)
async def test_exact_action_executes_once_only(boundary, family):
    client, ledger, _ = boundary
    grant = issue(family, boundary)
    await invoke(family, boundary, grant)
    await invoke(family, boundary, grant)
    assert len(client._transport.calls) == 1
    assert grant.uses_consumed == 1
    outcomes = [row["payload"]["outcome"] for row in ledger.replay("external_execution_result")]
    assert outcomes == ["succeeded", "definitely_not_executed"]


@pytest.mark.parametrize("field,value", [("account_lane_id", "another-lane"), ("trace_id", "another-trace")])
async def test_actual_scope_cannot_transfer_lane_or_trace(boundary, field, value):
    grant = issue("post", boundary)
    await invoke("post", boundary, grant, **{field: value})
    assert not boundary[0]._transport.calls
    assert grant.uses_consumed == 0


async def test_credential_account_must_match_approval(boundary):
    grant = issue("post", boundary)
    boundary[0].self_id = "different-credential-account"
    await invoke("post", boundary, grant)
    assert not boundary[0]._transport.calls
    assert grant.uses_consumed == 0


@pytest.mark.parametrize("mismatch", ["reply", "quote", "media"])
async def test_whole_publication_payload_is_frozen(boundary, mismatch):
    client, _, _ = boundary
    grant = issue("post", boundary)
    kwargs = {"in_reply_to": "victim-tweet"} if mismatch == "reply" else (
        {"quote_tweet_id": "victim-tweet"} if mismatch == "quote" else {"media_ids": ["unapproved-image"]})
    await client.create_tweet("approved content", draft_id="draft-1", capability_grant_id=grant.id,
        account_lane_id="test-lane", trace_id="test-trace", **kwargs)
    assert not client._transport.calls
    assert grant.uses_consumed == 0


async def test_concurrent_double_use_cannot_execute_twice(boundary):
    grant = issue("post", boundary)
    await asyncio.gather(invoke("post", boundary, grant), invoke("post", boundary, grant))
    assert len(boundary[0]._transport.calls) == 1


async def test_revocation_between_preparation_and_transport_stops_call(boundary, monkeypatch):
    client, ledger, _ = boundary
    grant = issue("post", boundary)
    record = ledger.record
    def revoke_after_preparation(event, payload=None):
        result = record(event, payload)
        if event == "external_execution_prepared":
            with get_db_session() as session:
                get_capability_service().revoke(session, grant.id, reason="revoked during preparation")
        return result
    monkeypatch.setattr(ledger, "record", revoke_after_preparation)
    await invoke("post", boundary, grant)
    assert not client._transport.calls
    assert grant.uses_consumed == 1
    assert ledger.replay("external_execution_result")[-1]["payload"]["reason"] == "prepared_authority_changed"


async def test_transport_failure_is_unknown_disarmed_revoked_and_never_retried(boundary):
    client, ledger, _ = boundary
    grant = issue("post", boundary)
    client._transport.fail = True
    await invoke("post", boundary, grant)
    await invoke("post", boundary, grant)
    assert len(client._transport.calls) == 1
    assert grant.revocation_status == "revoked"
    assert get_config().LIVE is False
    assert any(row["payload"]["outcome"] == "unknown" for row in ledger.replay("external_execution_result"))
    assert grant.uses_consumed == 1


async def test_unknown_direct_write_family_cannot_use_callback(boundary):
    client, _, _ = boundary
    await client._execute_write(endpoint="delete_account", enabled=True, default_result=False,
                                func=lambda: client._transport.calls.append("bypass"))
    assert client._transport.calls == []


def test_payload_cannot_hide_reply_or_quote_under_post_label():
    with pytest.raises(ValueError):
        publish_payload("approved", kind="post", in_reply_to="hidden")
    with pytest.raises(ValueError):
        publish_payload("approved", kind="reply", in_reply_to="one", quote_to="two")
    with pytest.raises(ValueError):
        publish_payload("approved", media_ids="123")


@pytest.mark.parametrize("state", ["unreadable_crisis", "rate_limited", "adapter_missing"])
async def test_unavailable_preconditions_do_not_consume_authority(boundary, monkeypatch, state):
    client, _, _ = boundary
    grant = issue("post", boundary)
    raw = client._transport
    if state == "unreadable_crisis":
        import runner
        monkeypatch.setattr(runner.crisis_service, "is_paused", lambda: None)
    elif state == "rate_limited":
        from services.ledger import get_rate_governor
        monkeypatch.setattr(get_rate_governor(), "allow", lambda _: False)
    else:
        client._transport = SimpleNamespace()
    await invoke("post", boundary, grant)
    assert not raw.calls
    assert grant.uses_consumed == 0


@pytest.mark.parametrize("tampering", ["scope", "use", "approval", "account", "crisis", "ledger_reset", "revocation_rollback", "lane", "breaker"])
async def test_prepared_authority_changes_cannot_reach_transport(boundary, monkeypatch, tampering):
    client, ledger, _ = boundary
    grant = issue("post", boundary)
    original = ledger.record
    def alter_after_prepare(event, payload=None):
        result = original(event, payload)
        if event == "external_execution_prepared":
            if tampering in {"scope", "use"}:
                from services.authority_state import authority_transaction
                with authority_transaction(ledger.path) as db:
                    if tampering == "scope":
                        row = db.execute("SELECT scope FROM grants WHERE id=?", (grant.id,)).fetchone()
                        value = json.loads(row["scope"])
                        value["target"] = "unapproved-account"
                        db.execute("UPDATE grants SET scope=? WHERE id=?", (json.dumps(value), grant.id))
                    else:
                        db.execute("UPDATE grants SET uses=0 WHERE id=?", (grant.id,))
            elif tampering == "ledger_reset":
                from pathlib import Path
                Path(ledger.path).write_text("")
            elif tampering == "revocation_rollback":
                original("capability_revoked", {"id": grant.id})
            elif tampering == "lane":
                with get_db_session() as session:
                    session.query(AccountLane).first().active = False
            elif tampering == "breaker":
                for _ in range(5):
                    client._record_failure("create_tweet")
            elif tampering == "approval":
                from db.models import ApprovalRequest
                with get_db_session() as session:
                    session.query(ApprovalRequest).filter(lambda a: a.id == grant.approval_request_id).first().status = "rejected"
            elif tampering == "account":
                client.self_id = "changed-account"
            else:
                import runner
                monkeypatch.setattr(runner.crisis_service, "is_paused", lambda: True)
        return result
    monkeypatch.setattr(ledger, "record", alter_after_prepare)
    await invoke("post", boundary, grant)
    assert client._transport.calls == []
    assert ledger.replay("external_execution_result")[-1]["payload"]["reason"] == "prepared_authority_changed"


@pytest.mark.parametrize("failed_receipt", ["preparation", "success"])
async def test_receipt_failure_stops_and_never_refunds_authority(boundary, monkeypatch, failed_receipt):
    client, ledger, _ = boundary
    grant = issue("post", boundary)
    original = ledger.record
    def unavailable(event, payload=None):
        if ((failed_receipt == "preparation" and event == "external_execution_prepared")
                or (failed_receipt == "success" and event == "external_execution_result"
                    and payload.get("outcome") == "succeeded")):
            raise OSError("synthetic ledger failure")
        return original(event, payload)
    monkeypatch.setattr(ledger, "record", unavailable)
    assert await invoke("post", boundary, grant) is None
    assert len(client._transport.calls) == (1 if failed_receipt == "success" else 0)
    assert grant.uses_consumed == 1 and grant.revocation_status == "revoked"
    assert get_config().LIVE is False
    expected = "unknown" if failed_receipt == "success" else "definitely_not_executed"
    assert ledger.replay("external_execution_result")[-1]["payload"]["outcome"] == expected


async def test_timeout_is_unknown_and_cannot_blindly_retry(boundary, monkeypatch):
    """Start the deadline clock only once the transport call begins (a deadline that passes before the worker runs
    safely refuses the write with zero calls), then verify the timed-out call is unknown and cannot blindly retry."""
    import threading
    client, ledger, _ = boundary
    grant = issue("post", boundary)
    started = threading.Event()
    release = threading.Event()
    completed = threading.Event()
    original_result = client._transport.result
    def held_result(kind, payload):
        value = original_result(kind, payload)
        started.set()
        release.wait(2)
        completed.set()
        return value
    monkeypatch.setattr(client._transport, "result", held_result)
    execute = client._execute_write
    async def short_timeout(**kwargs):
        return await execute(**kwargs, timeout=0.02)
    monkeypatch.setattr(client, "_execute_write", short_timeout)
    wait_for = asyncio.wait_for
    async def deadline_after_call(work, timeout):
        # Start the clock once the call is made: a deadline that passes first refuses the write, and nothing is sent.
        task = asyncio.ensure_future(work)
        while not started.is_set() and not task.done():
            await asyncio.sleep(0.005)
        return await wait_for(task, timeout)
    monkeypatch.setattr(asyncio, "wait_for", deadline_after_call)
    try:
        assert await invoke("post", boundary, grant) is None
        assert started.is_set()
        assert len(client._transport.calls) == 1
        assert grant.revocation_status == "revoked" and get_config().LIVE is False
        assert any(r["payload"].get("outcome") == "unknown" for r in ledger.replay("external_execution_result"))
        await invoke("post", boundary, grant)
        assert len(client._transport.calls) == 1
    finally:
        release.set()
        await asyncio.to_thread(completed.wait, 30)
        await asyncio.sleep(0.02)


async def test_a_call_that_outlasts_the_revocation_wait_still_ends_with_its_grant_revoked(boundary, monkeypatch):
    """The hung call holds the authority store, so the revocation at the deadline gives up. Before the fix nothing
    tried again and the grant stayed active; now the worker thread revokes it when the call ends."""
    import sqlite3
    import threading
    from services import authority_state
    client, ledger, _ = boundary
    grant = issue("post", boundary)
    started, release = threading.Event(), threading.Event()
    original_result, connect = client._transport.result, sqlite3.connect
    def held_result(kind, payload):
        value = original_result(kind, payload)
        started.set()
        release.wait(30)
        return value
    monkeypatch.setattr(client._transport, "result", held_result)
    execute = client._execute_write
    async def deadline_after_the_call_starts(**kwargs):
        attempt = asyncio.ensure_future(execute(**kwargs, timeout=60))
        assert await asyncio.to_thread(started.wait, 30)
        monkeypatch.setattr(authority_state.sqlite3, "connect", lambda *a, **k: connect(*a, **{**k, "timeout": 0.05}))
        attempt.cancel()                     # handled exactly as the deadline is
        return await attempt
    monkeypatch.setattr(client, "_execute_write", deadline_after_the_call_starts)
    try:
        assert await invoke("post", boundary, grant) is None
        assert grant.revocation_status == "active" and get_config().LIVE is False      # disarmed, not yet revoked
    finally:
        release.set()
    for _ in range(300):
        if grant.revocation_status == "revoked":
            break
        await asyncio.sleep(0.02)
    assert grant.revocation_status == "revoked" and len(client._transport.calls) == 1
    assert ledger.replay("capability_revoked")[-1]["payload"]["reason"] == "external_outcome_unknown"


@pytest.mark.parametrize("platform", ["linkedin", "mastodon"])
async def test_unimplemented_adapters_remain_inert_and_do_not_consume(boundary, platform):
    from services.linkedin_client import LinkedInClient
    from services.mastodon_client import MastodonClient
    from tests.grant_helpers import grant_metadata
    grant = mint_publish_grant(platform, "approved content")
    adapter = {"linkedin": LinkedInClient, "mastodon": MastodonClient}[platform](enabled=True, live=True)
    result = await adapter.publish(content="approved content", metadata=grant_metadata(grant))
    assert result.dry_run is True and grant.uses_consumed == 0


async def test_direct_x_adapter_implementation_cannot_bypass_raw_gate(boundary):
    from services.multiplexer import _XAdapter
    adapter = _XAdapter(boundary[0], enabled=True, live=True)
    result = await adapter._publish_impl(content="unapproved")
    assert result.dry_run is True and boundary[0]._transport.calls == []


@pytest.mark.parametrize("family,flag", [("like", "ENABLE_LIKES"), ("unlike", "ENABLE_LIKES"),
    ("repost", "ENABLE_REPOSTS"), ("follow", "ENABLE_FOLLOWS"), ("send_dm", "ENABLE_DMS"),
    ("upload_media", "ENABLE_MEDIA")])
async def test_feature_disabled_after_preparation_prevents_side_effect(boundary, monkeypatch, family, flag):
    client, ledger, _ = boundary
    grant = issue(family, boundary)
    original = ledger.record
    def disable(event, payload=None):
        value = original(event, payload)
        if event == "external_execution_prepared":
            monkeypatch.setattr(client.config, flag, False)
        return value
    monkeypatch.setattr(ledger, "record", disable)
    await invoke(family, boundary, grant)
    assert client._transport.calls == []
    assert grant.uses_consumed == 1


async def test_raw_closure_never_transfers_to_replacement_client(boundary, monkeypatch):
    from contextlib import contextmanager
    import services.publish_authority as authority
    client, _, _ = boundary
    raw, replacement = client._transport, RawAPI()
    grant = issue("post", boundary)
    original = authority.prepared_authority
    @contextmanager
    def swap_after_check(decision):
        with original(decision) as valid:
            client._transport = replacement
            yield valid
    monkeypatch.setattr(authority, "prepared_authority", swap_after_check)
    await invoke("post", boundary, grant)
    assert replacement.calls == []
    assert raw.calls == []


async def test_numeric_media_result_reference_is_durable(boundary, monkeypatch):
    client, ledger, _ = boundary
    grant = issue("upload_media", boundary)
    def upload(**kwargs):
        return SimpleNamespace(media_id=12345)
    monkeypatch.setattr(client._transport, "media_upload", upload)
    assert await invoke("upload_media", boundary, grant) == "12345"
    assert ledger.replay("external_execution_result")[-1]["payload"]["result_ref"] == "12345"


async def test_negative_platform_acknowledgment_is_unknown(boundary, monkeypatch):
    client, ledger, _ = boundary
    grant = issue("like", boundary)
    monkeypatch.setattr(client._transport, "like", lambda _: SimpleNamespace(data={"liked": False}))
    assert await invoke("like", boundary, grant) is False
    assert ledger.replay("external_execution_result")[-1]["payload"]["outcome"] == "unknown"
    assert grant.revocation_status == "revoked" and get_config().LIVE is False


@pytest.mark.parametrize("defect", ["missing", "platform", "action_type", "account_id", "currency",
    "nonzero", "bool", "text_cost", "expired", "short_window", "reference", "extra_field"])
async def test_unknown_or_mismatched_provider_cost_blocks_before_consumption(boundary, defect):
    from services.operator_line import OperatorLine
    from tests.grant_helpers import synthetic_cost_attestation
    client, ledger, _ = boundary
    payload = publish_payload("approved content")
    scope = make_scope(payload=payload, max_cost=1.0)
    attestation = synthetic_cost_attestation(scope)
    if defect == "missing":
        attestation = None
    elif defect in {"platform", "action_type", "account_id", "currency"}:
        attestation[defect] = "different"
    elif defect in {"nonzero", "bool", "text_cost"}:
        attestation["incremental_cost_ceiling"] = {"nonzero": 1.0, "bool": False, "text_cost": "0"}[defect]
    elif defect in {"expired", "short_window"}:
        attestation["valid_until"] = (datetime.now(UTC) + timedelta(minutes=-5 if defect == "expired" else 5)).isoformat()
    elif defect == "reference":
        attestation["pricing_reference"] = ""
    else:
        attestation["unapproved_extension"] = True
    with get_db_session() as session:
        session.add(AccountLane(id="test-lane", platform="x", active=True))
        grant = mint_scoped(get_capability_service(), session, OperatorLine(ledger=ledger),
                            scope, payload=payload, cost_attestation=attestation,
                            metadata={"cost_attestation": synthetic_cost_attestation(scope)})
    assert await invoke("post", boundary, grant) is None
    assert not client._transport.calls and grant.uses_consumed == 0


async def test_cost_attestation_cannot_change_after_human_approval(boundary):
    from db.models import ApprovalRequest
    grant = issue("post", boundary)
    with get_db_session() as session:
        request = session.query(ApprovalRequest).filter(lambda a: a.id == grant.approval_request_id).first()
        request.payload["cost_attestation"]["pricing_reference"] = "machine changed the human pricing statement"
    await invoke("post", boundary, grant)
    assert boundary[0]._transport.calls == [] and grant.uses_consumed == 0


@pytest.mark.parametrize("value", ["false", "true", 1, None])
async def test_nonboolean_live_is_never_readiness(boundary, monkeypatch, value):
    grant = issue("post", boundary)
    monkeypatch.setattr(get_config(), "LIVE", value)
    await invoke("post", boundary, grant)
    assert boundary[0]._transport.calls == [] and grant.uses_consumed == 0


@pytest.mark.parametrize("value", ["true", 1])
async def test_nonboolean_feature_flag_is_never_readiness(boundary, monkeypatch, value):
    grant = issue("like", boundary)
    monkeypatch.setattr(get_config(), "ENABLE_LIKES", value)
    assert await invoke("like", boundary, grant) is False
    assert boundary[0]._transport.calls == [] and grant.uses_consumed == 0


async def test_execution_reservation_serializes_revocation_after_inflight_attempt(boundary, monkeypatch):
    import threading
    client, _, _ = boundary
    grant = issue("post", boundary)
    started, release, attempted, revoked = (threading.Event() for _ in range(4))
    order = []
    original = client._transport.result
    def blocking_result(kind, payload):
        order.append("dispatch")
        assert not revoked.is_set()
        started.set()
        assert release.wait(2)
        value = original(kind, payload)
        order.append("transport_completed")
        return value
    monkeypatch.setattr(client._transport, "result", blocking_result)
    def revoke():
        attempted.set()
        with get_db_session() as session:
            get_capability_service().revoke(session, grant.id, reason="operator cancelled while in flight")
        order.append("revocation_committed")
        revoked.set()
    task = asyncio.create_task(invoke("post", boundary, grant))
    thread = None
    try:
        assert await asyncio.to_thread(started.wait, 1)
        thread = threading.Thread(target=revoke, daemon=True)
        thread.start()
        assert await asyncio.to_thread(attempted.wait, 1)
        assert not await asyncio.to_thread(revoked.wait, 0.05)
    finally:
        release.set()
        await task
        if thread:
            await asyncio.to_thread(thread.join, 2)
    assert revoked.is_set() and len(client._transport.calls) == 1
    assert order == ["dispatch", "transport_completed", "revocation_committed"]


async def test_unknown_receipt_blocks_remaining_batch_even_if_rearmed(boundary, monkeypatch):
    client, ledger, _ = boundary
    grant = mint_publish_grant("x", "approved content", uses=2)
    ledger.record("external_execution_result", {"capability_grant_id": grant.id,
        "execution_id": "prior-unknown-attempt", "outcome": "unknown"})
    monkeypatch.setattr(get_config(), "LIVE", True)
    await invoke("post", boundary, grant)
    assert client._transport.calls == [] and grant.uses_consumed == 0
    assert ledger.replay("write_gated")[-1]["payload"]["reason"] == "unresolved_external_outcome"


@pytest.mark.parametrize("family,method,bad_ack", [
    ("like", "like", True), ("like", "like", {"unrelated": 1}),
    ("like", "like", {"liked": 1}), ("unlike", "unlike", {"liked": True}),
    ("repost", "retweet", {"retweeted": "true"}), ("follow", "follow_user", {"ok": True}),
    ("send_dm", "send_direct_message", {"ok": True}),
    ("send_dm", "send_direct_message", {"dm_event_id": None}),
    ("send_dm", "send_direct_message", {"dm_event_id": True}),
])
async def test_malformed_positive_ack_is_unknown_never_success(boundary, monkeypatch, family, method, bad_ack):
    client, ledger, _ = boundary
    grant = issue(family, boundary)
    calls = []
    def response(*args, **kwargs):
        calls.append(True)
        return SimpleNamespace(data=bad_ack)
    monkeypatch.setattr(client._transport, method, response)
    assert await invoke(family, boundary, grant) is False
    await invoke(family, boundary, grant)
    assert len(calls) == 1 and grant.revocation_status == "revoked"
    assert get_config().LIVE is False
    receipts = ledger.replay("external_execution_result")
    assert any(r["payload"]["outcome"] == "unknown" for r in receipts)
    assert not any(r["payload"]["outcome"] == "succeeded" for r in receipts)


@pytest.mark.parametrize("family", ["post", "upload_media"])
@pytest.mark.parametrize("identifier", [None, True, [], {}, "", "None", 0])
async def test_missing_or_malformed_remote_id_never_becomes_success(boundary, monkeypatch, family, identifier):
    client, ledger, _ = boundary
    grant = issue(family, boundary)
    if family == "post":
        monkeypatch.setattr(client._transport, "create_tweet", lambda **kwargs: SimpleNamespace(data={"id": identifier}))
    else:
        monkeypatch.setattr(client._transport, "media_upload", lambda **kwargs: SimpleNamespace(media_id=identifier))
    assert await invoke(family, boundary, grant) is None
    assert grant.revocation_status == "revoked" and get_config().LIVE is False
    assert ledger.replay("external_execution_result")[-1]["payload"]["outcome"] == "unknown"
