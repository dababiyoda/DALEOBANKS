"""Cohorts on a learning path, and an archive people can search.

A step completes only against a verified, voluntary advancement action by
that member. Attendance, clicks, and time spent do not move anyone along.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from db.models import (
    AdvancementAction, ClaimRecord, CohortRecord, ContentRecord,
    ParticipantRecord, TerritoryNode,
)
from services.ledger import DecisionLedger, get_ledger


class CommunityError(ValueError):
    """A cohort step was not earned or not consented to."""


class CommunityOperatingSystem:
    def __init__(self, ledger: Optional[DecisionLedger] = None) -> None:
        self._ledger = ledger

    @property
    def ledger(self) -> DecisionLedger:
        return self._ledger or get_ledger()

    def create_cohort(
        self, session: Any, *, name: str, purpose: str, node_ids: Sequence[str],
    ) -> CohortRecord:
        path = list(dict.fromkeys(node_ids))
        if not name.strip() or not purpose.strip():
            raise CommunityError("a cohort requires a name and a purpose")
        known = {n.id for n in session.query(TerritoryNode).all()}
        if not path or not set(path) <= known:
            raise CommunityError("a cohort path must be registered territory nodes")
        cohort = CohortRecord(name=name.strip(), purpose=purpose.strip(), node_ids=path)
        session.add(cohort)
        session.commit()
        self.ledger.record("cohort_created", {"cohort_id": cohort.id, "steps": len(path)})
        return cohort

    def join(self, session: Any, *, cohort_id: str, participant_id: str) -> CohortRecord:
        cohort = self._cohort(session, cohort_id)
        self._consenting(session, participant_id)
        if participant_id in cohort.progress:
            raise CommunityError("participant is already in this cohort")
        cohort.progress[participant_id] = []
        session.commit()
        self.ledger.record("cohort_joined", {
            "cohort_id": cohort.id, "participant_id": participant_id})
        return cohort

    def complete_step(
        self, session: Any, *, cohort_id: str, participant_id: str,
        advancement_action_id: str,
    ) -> CohortRecord:
        """Complete the member's next step with one verified action."""
        cohort = self._cohort(session, cohort_id)
        self._consenting(session, participant_id)
        if participant_id not in cohort.progress:
            raise CommunityError("participant has not joined this cohort")
        done = cohort.progress[participant_id]
        if len(done) >= len(cohort.node_ids):
            raise CommunityError("path is already complete")
        action = session.query(AdvancementAction).filter(
            lambda a: a.id == advancement_action_id).first()
        if (action is None or action.participant_id != participant_id
                or not action.verified or not action.voluntary):
            raise CommunityError(
                "a step requires this member's own verified, voluntary action")
        if any(step["action_id"] == action.id for step in done):
            raise CommunityError("one action completes one step")
        done.append({"node_id": cohort.node_ids[len(done)], "action_id": action.id})
        session.commit()
        self.ledger.record("cohort_step_completed", {
            "cohort_id": cohort.id, "participant_id": participant_id,
            "step": len(done), "of": len(cohort.node_ids)})
        return cohort

    def progress(self, session: Any) -> List[Dict[str, Any]]:
        return [{
            "cohort": c.name, "members": len(c.progress), "steps": len(c.node_ids),
            "completed": sum(len(d) == len(c.node_ids) for d in c.progress.values()),
        } for c in session.query(CohortRecord).all()]

    @staticmethod
    def _cohort(session: Any, cohort_id: str) -> CohortRecord:
        row = session.query(CohortRecord).filter(lambda c: c.id == cohort_id).first()
        if row is None:
            raise CommunityError("cohort is not registered")
        return row

    @staticmethod
    def _consenting(session: Any, participant_id: str) -> None:
        row = session.query(ParticipantRecord).filter(
            lambda p: p.id == participant_id).first()
        if row is None:
            raise CommunityError("participant is not registered")
        if row.consent_state not in ("CONTACT", "RESEARCH"):
            raise CommunityError("cohort membership requires consent on record")


def search_archive(session: Any, query: str, *, limit: int = 20) -> List[Dict[str, Any]]:
    """Find content by topic, thesis, or claim. Every word must match.

    Corrected pieces are returned and flagged, never hidden: someone finding
    an old piece is exactly who needs to know it was wrong.
    """
    words = query.lower().split()
    if not words:
        return []
    claims = {c.id: c.statement for c in session.query(ClaimRecord).all()}
    hits = []
    for row in session.query(ContentRecord).all():
        text = " ".join([row.topic, row.thesis, row.counterargument,
                         *(claims.get(i, "") for i in row.claim_ids)]).lower()
        if all(w in text for w in words):
            hits.append((row.created_at, {
                "content_id": row.id, "topic": row.topic, "thesis": row.thesis,
                "status": row.status, "corrected": bool(row.correction_ids),
                "correction_ids": list(row.correction_ids)}))
    hits.sort(key=lambda h: h[0], reverse=True)
    return [h[1] for h in hits[:limit]]


__all__ = ["CommunityError", "CommunityOperatingSystem", "search_archive"]
