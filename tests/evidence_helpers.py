"""Offline operator-attested observation fixtures; never real-world evidence."""
from datetime import UTC, datetime, timedelta

from db.models import OpportunityPacket
from services.validation_results import attest_result_intake, record_result
from services.security import RequestContext


def external_provenance(**changes):
    return {"mode": "observed", "evidence_origin": "external", "external": True,
            "evidence_verified": True, **changes}


def operator_context():
    return RequestContext(request_id="offline-test", subject="offline-test-operator",
                          roles=["admin"], client_ip="testclient")


def attested_result(session, *, ledger=None, packet=None, tier="conversation", quality=0.6,
                    classification="success", metadata=None, **overrides):
    packet = packet or OpportunityPacket(source="test", core_thesis="offline test observation")
    if not session.query(OpportunityPacket).filter(lambda p: p.id == packet.id).first():
        session.add(packet)
        session.commit()
    end = datetime.now(UTC) - timedelta(seconds=1)
    data = {
        "opportunity_packet_id": packet.id, "validation_type": "test_observation",
        "observation_window_start": (end-timedelta(hours=72)).isoformat(),
        "observation_window_end": end.isoformat(), "evidence_tier": tier,
        "evidence_quality": quality, "result_classification": classification,
        "raw_evidence_refs": ["test:capture:"+packet.id],
        "measured_outcomes": {"substantive_replies": 0 if classification == "negative" else 3},
        "metadata": external_provenance(offline_test_fixture=True, **(metadata or {})),
    }
    if tier == "payment":
        data["measured_outcomes"] = {"paid_count": 1, "revenue_amount": 10.0, "currency": "USD"}
        data["metadata"]["payment_verification"] = {
            "status": "settled", "method": "operator_transaction_review",
            "verified_by": "offline-test-operator", "amount": 10.0, "count": 1,
            "currency": "USD", "receipt_refs": list(data["raw_evidence_refs"]),
        }
    data.update(overrides)
    receipt = attest_result_intake(data, context=operator_context(), ledger=ledger)
    return record_result(session, data, operator="offline-test-operator", ledger=ledger,
                         operator_attestation_receipt=receipt)[0]
