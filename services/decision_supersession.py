"""DALEOBANKS's receiving leg for decision supersessions (Kernel contract ``decision-supersession``).

When a decision a private draft was written from is revised, the Kernel sends one signed
``decision.supersede`` message. This module applies it to DALEOBANKS's own durable inbox (the Kernel-owned
``adapters.supersession_inbox``, pinned through ``uniimente-kernel-boundaries``) and answers with a signed
acknowledgment:

- a draft whose decision no longer supports it is **withdrawn**; its replacement text, derived by the Kernel
  from the current decision, is kept as a new private draft that is held for the founder (never published by
  this module);
- ``publication_block`` is consulted by the one publication seam (``services.publish_authority``): a
  withdrawn draft can never become eligible for publication, and when a supersession inbox is configured but
  cannot be read, every publication is withheld (fail closed) instead of risking stale content.

Drafts that no decision supersession names are unaffected (causal containment). Nothing here publishes,
contacts anyone or creates authority.
"""
from __future__ import annotations

import json
import os
import sys

from adapters import supersession_inbox as si

OWNER = "daleobanks"
STATE_ENV = "UNIIMENTE_SUPERSESSION_STATE"


def apply(body: dict) -> list:
    results = []
    revision = body["decision"]["revision"]
    for dep in body["dependents"]:
        if dep["kind"] != "draft":
            raise si.SupersessionError(f"DALEOBANKS does not own dependents of kind {dep['kind']!r}")
        draft_id = dep.get("resource") or dep["id"]
        if dep["disposition"] == "stands":
            results.append({"id": draft_id, "kind": "draft", "disposition": "stands"})
            continue
        if dep["disposition"] == "reconcile_required":
            # already published: nothing is unpublished here; the record says it needs a correction decision
            results.append({"id": draft_id, "kind": "draft", "disposition": "reconcile_required",
                            "state": dep.get("state")})
            continue
        replacement = f"{draft_id}:correction:r{revision}"
        results.append({"id": draft_id, "kind": "draft", "disposition": "withdrawn",
                        "replaced_by": replacement if dep.get("replacement_text") else None})
        if dep.get("replacement_text"):
            results.append({"id": replacement, "kind": "draft", "disposition": "held_for_founder",
                            "text": dep["replacement_text"], "replaces": draft_id})
    return results


def open_inbox(read_only: bool = False) -> si.SupersessionInbox:
    return si.SupersessionInbox(os.environ[STATE_ENV], os.environ["UNIIMENTE_CONSTITUTION_HASH"], owner=OWNER,
                                legal_principal=os.environ.get("UNIIMENTE_LEGAL_PRINCIPAL", ""), read_only=read_only)


def publication_block(draft_id: str) -> str | None:
    """Why this draft may not be published because of a decision supersession, or None.

    No inbox configured: None (this organ has no decision-dependent drafts). Configured but unreadable: blocked,
    since DALEOBANKS cannot then establish whether any draft's decision basis is still valid."""
    if not os.environ.get(STATE_ENV):
        return None
    try:
        try:
            # lstat, not exists(): exists() also says no for a dangling link or a directory it may not read.
            os.lstat(os.environ[STATE_ENV])
        except FileNotFoundError:
            return None                            # configured, nothing received yet: no draft depends on one
        inbox = open_inbox(read_only=True)
        try:
            row = inbox.disposition_of(draft_id) if draft_id else None
        finally:
            inbox.close()
    except Exception as exc:                       # noqa: BLE001 - any failure to read is a reason to withhold
        return f"decision_basis_unverifiable: {type(exc).__name__}"
    # A replacement held for the founder may be published, but only through the founder's own grant (checked by
    # the caller); every other disposition the revised decision gave this draft withholds it.
    if row is None or row["disposition"] in ("stands", "held_for_founder"):
        return None
    return f"draft_{row['disposition']}_by_supersession"


def _wait_for_publications_in_flight() -> None:
    from services.authority_state import authority_transaction
    from services.capability import get_capability_service
    with authority_transaction(get_capability_service().ledger.path):
        pass


def serve_stdin() -> None:
    """One message in (``{"headers", "body"}`` on stdin), one signed acknowledgment out (stdout).

    The message is applied first, so it blocks every later publication at once. The acknowledgment then waits for
    any publication already holding the authority reservation: once the Kernel reads "applied", no draft it
    withdrew can still be on its way out. If that wait times out there is no acknowledgment, and the Kernel's
    redelivery is answered ``duplicate`` after the same wait."""
    msg = json.loads(sys.stdin.read())
    inbox = open_inbox()
    try:
        ack = inbox.receive(msg["headers"], msg["body"].encode(), apply)
    finally:
        inbox.close()
    _wait_for_publications_in_flight()
    print(json.dumps(ack))
