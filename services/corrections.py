"""Correction ledger: being wrong in public, handled.

Issuing a correction freezes the claim at once. Content built on it cannot be
created, localized, or shadow-published until it is rebuilt on a corrected
claim. History is append-only: the original statement stays on the record,
because a correction that erases what was wrong is a cover-up.

Nothing here publishes. A correction becomes PUBLISHED only when someone
supplies a reference to where it actually appeared.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Dict, List, Optional

from db.models import (
    ClaimRecord, ContentRecord, CorrectionRecord, PublicationReceipt,
)
from services.compounding_ledger import is_internal_reference
from services.ledger import DecisionLedger, get_ledger


class CorrectionError(ValueError):
    """A correction was incomplete, out of order, or unevidenced."""


class CorrectionLedger:
    def __init__(self, ledger: Optional[DecisionLedger] = None) -> None:
        self._ledger = ledger

    @property
    def ledger(self) -> DecisionLedger:
        return self._ledger or get_ledger()

    def issue(
        self, session: Any, *, claim_id: str, corrected_statement: str,
        reason: str, evidence_ref: str, material: bool,
    ) -> CorrectionRecord:
        """Record that a claim was wrong, and freeze everything built on it."""
        claim = session.query(ClaimRecord).filter(lambda c: c.id == claim_id).first()
        if claim is None:
            raise CorrectionError("claim is not registered")
        if claim.evidence_status == "CORRECTED":
            raise CorrectionError(
                "claim is already corrected; correct the replacement claim instead")
        for label, value in (("corrected_statement", corrected_statement),
                             ("reason", reason), ("evidence_ref", evidence_ref)):
            if not (value or "").strip():
                raise CorrectionError(f"a correction requires {label}")
        if corrected_statement.strip() == claim.statement:
            raise CorrectionError("the corrected statement is the original statement")

        affected = session.query(ContentRecord).filter(
            lambda c: claim.id in c.claim_ids).all()
        ids = {c.id for c in affected}
        # Only a real publication creates an audience that must be told.
        reached = [r.id for r in session.query(PublicationReceipt).filter(
            lambda r: r.content_id in ids and r.external_effect).all()]
        record = CorrectionRecord(
            claim_id=claim.id, original_statement=claim.statement,
            corrected_statement=corrected_statement.strip(),
            reason=reason.strip(), evidence_ref=evidence_ref.strip(),
            material=material, affected_content_ids=sorted(ids),
            affected_receipt_ids=reached,
        )
        session.add(record)
        claim.evidence_status = "CORRECTED"
        for content in affected:
            content.correction_ids.append(record.id)
            content.status = "CORRECTION_REQUIRED"
        session.commit()
        self.ledger.record("correction_issued", {
            "correction_id": record.id, "claim_id": claim.id, "material": material,
            "affected_content": len(ids), "published_receipts": len(reached),
        })
        return record

    def record_published(
        self, session: Any, *, correction_id: str, external_ref: str,
    ) -> CorrectionRecord:
        """The correction ran where the original audience could see it."""
        record = self._get(session, correction_id)
        if record.status != "ISSUED":
            raise CorrectionError(f"correction is already {record.status}")
        self._external(external_ref)
        record.status, record.published_ref = "PUBLISHED", external_ref.strip()
        record.published_at = datetime.now(UTC).isoformat()
        session.commit()
        self.ledger.record("correction_published", {"correction_id": record.id})
        return record

    def record_acknowledged(
        self, session: Any, *, correction_id: str, external_ref: str,
    ) -> CorrectionRecord:
        """Someone who saw the original acknowledged the correction."""
        record = self._get(session, correction_id)
        if record.status != "PUBLISHED":
            raise CorrectionError("only a published correction can be acknowledged")
        self._external(external_ref)
        record.status, record.acknowledged_ref = "ACKNOWLEDGED", external_ref.strip()
        session.commit()
        self.ledger.record("correction_acknowledged", {"correction_id": record.id})
        return record

    def outstanding(self, session: Any) -> List[Dict[str, Any]]:
        """Material errors people were shown and have not been told about."""
        return [
            {"correction_id": c.id, "corrected_statement": c.corrected_statement,
             "published_receipts": c.affected_receipt_ids}
            for c in session.query(CorrectionRecord).all()
            if c.material and c.status == "ISSUED" and c.affected_receipt_ids
        ]

    @staticmethod
    def _external(ref: str) -> None:
        if is_internal_reference(ref or ""):
            raise CorrectionError(
                "requires an external reference: where it appeared or who responded")

    @staticmethod
    def _get(session: Any, correction_id: str) -> CorrectionRecord:
        record = session.query(CorrectionRecord).filter(
            lambda c: c.id == correction_id).first()
        if record is None:
            raise CorrectionError("correction is not registered")
        return record


__all__ = ["CorrectionError", "CorrectionLedger"]
