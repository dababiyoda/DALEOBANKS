"""DALEOBANKS's receiving leg: a reversed decision withdraws its drafts and blocks their publication."""
import json
import secrets

import pytest

from adapters import bridge_transport as bt
from adapters import supersession_inbox as si

LINEAGE = "pilot:00000000000d"


@pytest.fixture
def organ(tmp_path, monkeypatch):
    monkeypatch.setenv("UNIIMENTE_BRIDGE_KEY_KERNEL", secrets.token_hex(32))
    monkeypatch.setenv("UNIIMENTE_BRIDGE_KEY_DALEOBANKS", secrets.token_hex(32))
    monkeypatch.setenv("UNIIMENTE_SUPERSESSION_STATE", str(tmp_path / "inbox.jsonl"))
    monkeypatch.setenv("UNIIMENTE_CONSTITUTION_HASH", "sha256:" + "0" * 64)
    monkeypatch.setenv("UNIIMENTE_LEGAL_PRINCIPAL", "alfonso_lopez")
    from services import decision_supersession as ds
    return ds


def message(rev, deps, verdict="WALK_AWAY"):
    body = {"schema": si.SCHEMA, "supersession_id": si.supersession_id(LINEAGE, rev, "daleobanks"),
            "lineage": LINEAGE, "recipient": "daleobanks", "reason": "economics changed",
            "decision": {"id": f"d{rev}", "verdict": verdict, "basis_digest": "sha256:00", "revision": rev},
            "superseded": None if rev == 1 else {"id": f"d{rev - 1}", "verdict": "CONDITIONAL"},
            "dependents": deps, "provenance": {"mission_id": "m"},
            "authority": {"authority_created": False, "financial_authority": False}}
    raw = json.dumps(body, sort_keys=True).encode()
    headers = bt.build_headers(raw, identity="kernel", schema_version=si.WIRE_VERSION, recipient="daleobanks",
                               operation=si.OPERATION, trace_id=LINEAGE,
                               idempotency_key=body["supersession_id"][7:39])
    return headers, raw


def receive(ds, headers, raw):
    inbox = ds.open_inbox()
    try:
        return json.loads(inbox.receive(headers, raw, ds.apply)["body"])
    finally:
        inbox.close()


def test_withdrawn_draft_is_blocked_and_its_correction_is_held_for_the_founder(organ):
    ds = organ
    deps = [{"id": "draft-1", "kind": "draft", "disposition": "withdrawn", "replacement_text": "Walking away."},
            {"id": "draft-2", "kind": "draft", "disposition": "stands"}]
    ack = receive(ds, *message(2, deps))
    assert ack["status"] == "applied" and ack["authority_created"] is False
    assert ds.publication_block("draft-1") == "draft_withdrawn_by_supersession"
    assert ds.publication_block("draft-2") is None
    assert ds.publication_block("draft-1:correction:r2") is None       # publishable only through a founder grant
    assert ds.publication_block("unrelated-draft") is None              # causal containment


def test_duplicate_is_idempotent_and_an_older_revision_changes_nothing(organ):
    ds = organ
    h, raw = message(2, [{"id": "draft-1", "kind": "draft", "disposition": "withdrawn"}])
    assert receive(ds, h, raw)["status"] == "applied"
    assert receive(ds, h, raw)["status"] == "duplicate"
    assert receive(ds, *message(1, [{"id": "draft-1", "kind": "draft", "disposition": "stands"}],
                                verdict="CONDITIONAL"))["status"] == "stale_ignored"
    assert ds.publication_block("draft-1") == "draft_withdrawn_by_supersession"


def test_tampered_or_foreign_messages_are_refused(organ):
    ds = organ
    h, raw = message(2, [{"id": "draft-1", "kind": "draft", "disposition": "withdrawn"}])
    with pytest.raises(bt.BridgeSecurityError):
        receive(ds, h, raw.replace(b"draft-1", b"draft-9"))
    with pytest.raises(si.SupersessionError):
        receive(ds, *message(2, [{"id": "c1", "kind": "commitment", "disposition": "withdrawn"}]))


def test_unreadable_inbox_withholds_every_publication(organ, tmp_path):
    ds = organ
    (tmp_path / "inbox.jsonl").write_text("not a ledger\n")
    assert ds.publication_block("any-draft").startswith("decision_basis_unverifiable")


def test_publish_seam_refuses_a_withdrawn_draft_before_any_grant_use(organ):
    ds = organ
    receive(ds, *message(2, [{"id": "draft-1", "kind": "draft", "disposition": "withdrawn"}]))
    from services.publish_authority import authorize_write
    decision = authorize_write(action_type="post", resource="draft-1", target="x", grant_id="g-1")
    assert not decision.allowed and decision.reason == "draft_withdrawn_by_supersession"
