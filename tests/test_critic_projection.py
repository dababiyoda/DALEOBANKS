"""WMI critic extension is schema-bounded data, never executable authority."""
import copy
import json
from pathlib import Path

import pytest

from db.models import OpportunityPacket, VentureAssessment
from db.session import get_db_session, init_db
from services.critic_findings import PREFIX, decode_findings
from services.decision_episode import build_episode
from services.ledger import DecisionLedger


def fixture():
    return json.loads((Path(__file__).parent / "evidence/critic-findings-v1.json").read_text())


def reasons(outputs):
    return [PREFIX + json.dumps(value, sort_keys=True, separators=(",", ":")) for value in outputs]


def test_current_wmi_fixture_decodes_six_structured_critics():
    outputs = fixture()["critic_outputs"]
    assert decode_findings(reasons(outputs)) == outputs
    assert len(outputs) == 6
    assert all(o["provenance"]["execution_authority"] is False for o in outputs)


@pytest.mark.parametrize("change", ["role_missing", "duplicate_role", "authority", "nan", "unknown_field", "missing_field"])
def test_malformed_critics_fail_closed(change):
    outputs = copy.deepcopy(fixture()["critic_outputs"])
    if change == "role_missing":
        outputs.pop()
    elif change == "duplicate_role":
        outputs[-1] = copy.deepcopy(outputs[0])
    elif change == "authority":
        outputs[0]["provenance"]["execution_authority"] = True
    elif change == "nan":
        outputs[0]["confidence"] = float("nan")
    elif change == "unknown_field":
        outputs[0]["execute"] = "publish"
    else:
        outputs[0].pop("claims_examined")
    with pytest.raises(ValueError):
        decode_findings(reasons(outputs))


def test_duplicate_json_keys_and_oversized_envelopes_are_rejected():
    with pytest.raises(ValueError):
        decode_findings([PREFIX+'{"critic_type":"execution","critic_type":"market_evidence"}'])
    with pytest.raises(ValueError):
        decode_findings([PREFIX+' ' * 48001])


def test_episode_keeps_invalid_critic_stage_missing_and_assessment_visible(tmp_path):
    init_db()
    ledger = DecisionLedger(path=str(tmp_path / "ledger.jsonl"))
    with get_db_session() as session:
        packet = OpportunityPacket(source="test", core_thesis="synthetic test")
        assessment = VentureAssessment(opportunity_packet_id=packet.id,
            go_no_go="defer", reasons=[PREFIX+'{"execute":"publish now"}'])
        session.add(packet)
        session.add(assessment)
        session.commit()
        episode = build_episode(session, packet.id, ledger)
    assert "critic_outputs" in episode["missing_stages"]
    assert episode["critic_output_errors"][0]["state"] == "invalid_or_incomplete"
    assert episode["venture_assessment"] and episode["final_decision"] == "defer"
    assert ledger.entries() == []
