"""DALEOBANKS's receiving leg: a reversed decision withdraws its drafts and blocks their publication."""
import io
import json
import os
import secrets
import subprocess
import sys
import threading

import pytest

from adapters import bridge_transport as bt
from adapters import supersession_inbox as si
from tests.test_lastmile_authority import boundary, invoke, issue  # noqa: F401 - boundary is a fixture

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


WITHDRAW = [{"id": "draft-1", "kind": "draft", "disposition": "withdrawn"}]


async def test_a_draft_withdrawn_after_authorization_is_never_sent(organ, boundary, monkeypatch):
    """The withdrawal lands between spending the grant and the raw call, where only the final recheck can see it."""
    ds = organ
    client, ledger, _ = boundary
    grant = issue("post", boundary)
    record = ledger.record

    def withdraw_once_prepared(event, payload, *args, **kwargs):
        entry = record(event, payload, *args, **kwargs)
        if event == "external_execution_prepared":
            receive(ds, *message(2, WITHDRAW))
        return entry
    monkeypatch.setattr(ledger, "record", withdraw_once_prepared)
    await invoke("post", boundary, grant)
    assert ds.publication_block("draft-1") == "draft_withdrawn_by_supersession"
    assert client._transport.calls == []


async def test_a_draft_no_supersession_names_is_still_sent(organ, boundary):
    receive(organ, *message(2, [{"id": "draft-9", "kind": "draft", "disposition": "withdrawn"}]))
    await invoke("post", boundary, issue("post", boundary))
    assert len(boundary[0]._transport.calls) == 1


@pytest.mark.parametrize("kind", ["dangling link", "link loop", "parent is a file", "directory"])
def test_an_inbox_that_cannot_be_reached_withholds_every_publication(organ, tmp_path, monkeypatch, kind):
    state = tmp_path / "odd.jsonl"
    if kind == "dangling link":
        state.symlink_to(tmp_path / "gone")
    elif kind == "link loop":
        state.symlink_to(state)
    elif kind == "parent is a file":
        (tmp_path / "file").write_text("")
        state = tmp_path / "file" / "inbox.jsonl"
    else:
        state.mkdir()
    monkeypatch.setenv(organ.STATE_ENV, str(state))
    assert (organ.publication_block("any-draft") or "").startswith("decision_basis_unverifiable")


def test_a_failure_while_reading_dispositions_withholds_the_publication(organ, monkeypatch):
    receive(organ, *message(2, WITHDRAW))

    def broken(self, dependent_id):
        raise OSError("read failed")
    monkeypatch.setattr(si.SupersessionInbox, "disposition_of", broken)
    assert organ.publication_block("draft-1") == "decision_basis_unverifiable: OSError"


def test_nothing_received_yet_blocks_nothing(organ):
    assert organ.publication_block("any-draft") is None


def test_the_acknowledgment_waits_for_a_publication_in_flight(organ, boundary, monkeypatch):
    """The withdrawal takes effect at once; "applied" is said only when no publication can still be on its way."""
    ds = organ
    from services.authority_state import authority_transaction
    headers, raw = message(2, WITHDRAW)
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"headers": headers, "body": raw.decode()})))
    monkeypatch.setattr(sys, "stdout", out)
    reached = threading.Event()
    wait = ds._wait_for_publications_in_flight

    def waiting():
        reached.set()
        wait()
    monkeypatch.setattr(ds, "_wait_for_publications_in_flight", waiting)
    receiver = threading.Thread(target=ds.serve_stdin)
    with authority_transaction(boundary[1].path):
        receiver.start()
        assert reached.wait(10)
        assert ds.publication_block("draft-1") == "draft_withdrawn_by_supersession"
        receiver.join(0.3)
        assert receiver.is_alive() and out.getvalue() == ""
    receiver.join(10)
    assert json.loads(json.loads(out.getvalue())["body"])["status"] == "applied"


def test_the_served_acknowledgment_is_the_only_output(organ, tmp_path):
    headers, raw = message(2, WITHDRAW)
    done = subprocess.run([sys.executable, "-c", "from services.decision_supersession import serve_stdin; serve_stdin()"],
                          input=json.dumps({"headers": headers, "body": raw.decode()}), text=True, capture_output=True,
                          timeout=60, env={**os.environ, "AUTHORITY_DB_PATH": str(tmp_path / "authority.sqlite3")})
    assert done.returncode == 0, done.stderr
    assert json.loads(json.loads(done.stdout)["body"])["status"] == "applied"
