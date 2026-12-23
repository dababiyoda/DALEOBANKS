"""Record real events through the CLI, and refuse the ones that did not happen."""

import json

import pytest

from daleobanks.__main__ import main
from db.models import ClaimRecord, ContentRecord, PublicationReceipt
from db.session import get_db_session, init_db
from services.community import search_archive
from services.corrections import CorrectionError, CorrectionLedger
from services.media_operating_system import (
    MediaOperatingSystem, MediaOperatingSystemError,
)


@pytest.fixture
def cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DB_SNAPSHOT_PATH", str(tmp_path / "s.jsonl"))
    monkeypatch.setenv("PERSIST_STORE", "true")
    monkeypatch.chdir(tmp_path)

    def run(*argv, ok=True):
        code = main(list(argv))
        out = json.loads(capsys.readouterr().out)
        assert (code == 0) is ok, out
        return out

    def record(event, ok=True, **data):
        out = run("record", event, "--data", json.dumps(data), ok=ok)
        return out["record"] if ok else out["refused"]

    run.record = record
    return run


def _person(cli):
    pid = cli.record("participant", handle_ref="p-1", purposes=["cohort"],
                     retention_until="2027-12-31")["id"]
    cli.record("consent", participant_id=pid, consent_state="CONTACT", evidence_ref="form 1")
    return pid


def test_sale_then_refund_moves_revenue_both_ways(cli):
    pid = _person(cli)
    sale = dict(participant_id=pid, offer="workshop", amount=40.0,
                reconciliation_ref="bank line 9", delivered=True, accepted=True)
    assert "bool" in cli.record("sale", ok=False, **{**sale, "delivered": "false"})
    assert "missing" in cli.record("sale", ok=False, participant_id=pid)
    assert cli("record", "sale", "--data", '{"amount": NaN}', ok=False)
    cid = cli.record("sale", **sale)["id"]
    assert cli("report")["REVENUE"] == 40.0
    cli.record("refund", commerce_id=cid, refund_ref="bank line 12", reason="asked")
    assert cli("report")["REVENUE"] == 0
    assert "already" in cli.record("refund", ok=False, commerce_id=cid,
                                   refund_ref="x", reason="y")


def test_handoff_cannot_be_sent_after_consent_is_withdrawn(cli):
    pid = _person(cli)
    hid = cli.record("handoff", participant_id=pid, destination="pumpstation",
                     need_detected="capital", eligibility_checked=True,
                     eligibility_note="ok", disclosure_text="affiliated",
                     consent_evidence_ref="form 1")["id"]
    cli.record("consent", participant_id=pid, consent_state="WITHDRAWN", evidence_ref="")
    assert "WITHDRAWN" in cli.record("handoff-outcome", ok=False, handoff_id=hid,
                                     status="SENT", outcome="")
    cli.record("handoff-outcome", handoff_id=hid, status="WITHDRAWN", outcome="left")


def test_cohort_step_needs_the_members_own_verified_action(cli):
    cli("seed")
    pid = _person(cli)
    from db.models import TerritoryNode
    with get_db_session() as s:
        nodes = [n.id for n in s.query(TerritoryNode).all()][:1]
    cohort = cli.record("cohort", name="first", purpose="learn", node_ids=nodes)["id"]
    cli.record("cohort-join", cohort_id=cohort, participant_id=pid)
    act = dict(participant_id=pid, action_type="cohort_joined", description="d", voluntary=True)
    weak = cli.record("advancement", **act)["id"]
    step = dict(cohort_id=cohort, participant_id=pid)
    assert "verified" in cli.record("cohort-step", ok=False, advancement_action_id=weak, **step)
    good = cli.record("advancement", verification_method="review",
                      verification_evidence_ref="ticket 4", **act)["id"]
    cli.record("cohort-step", advancement_action_id=good, **step)
    assert cli("report")["COHORTS"][0]["completed"] == 1


def test_correction_freezes_dependent_content_and_owes_the_audience():
    init_db()
    with get_db_session() as s:
        claim = ClaimRecord(statement="Fees average 9 percent")
        content = ContentRecord(topic="Remittance fees", claim_ids=[claim.id])
        for row in (claim, content,
                    PublicationReceipt(content_id=content.id, external_effect=True)):
            s.add(row)
        ledger = CorrectionLedger()
        fix = ledger.issue(s, claim_id=claim.id, corrected_statement="Fees average 6 percent",
                           reason="misread table", evidence_ref="table 2", material=True)
        assert claim.statement == "Fees average 9 percent"  # history kept
        with pytest.raises(MediaOperatingSystemError, match="corrected"):
            MediaOperatingSystem._claims(s, [claim.id])
        assert ledger.outstanding(s)
        with pytest.raises(CorrectionError, match="external"):
            ledger.record_published(s, correction_id=fix.id, external_ref="docs/fix.md")
        ledger.record_published(s, correction_id=fix.id, external_ref="https://example.org/p/1")
        assert not ledger.outstanding(s)
        assert search_archive(s, "remittance FEES")[0]["corrected"] is True
        assert search_archive(s, "remittance zebra") == []
