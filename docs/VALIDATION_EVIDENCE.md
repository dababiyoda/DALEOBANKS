# Validation evidence intake and episode reconstruction

## Boundary

`POST /api/validation-results` remains admin-only and inert. It records an
operator attestation. It does not verify that an economic claim is true,
publish content, issue a grant, change LIVE, or start another experiment.

New results require a completed, ordered, timezone-aware observation window,
finite quality in `[0, 1]`, allowed classification and tier, and valid supplied
packet, assessment, lane and grant relationships. Blank optional grant or
assessment references are allowed for passive observations; missing stages
remain visible in the episode. Objections, qualitative notes and zero-valued
measurements are retained.

Original input goes to the existing raw vault. Sanitized text, nested data,
injection-risk scan and the vault reference remain reconstructable. Raw evidence
references are exact identifiers: intake never fetches them or executes them.
A record hash binds the full stored result to a ledger receipt. Receipt failure
prevents insertion. Snapshot failure removes the candidate from the current
store and attempts a diagnostic receipt. An orphan receipt cannot itself count
as outcome evidence because metrics require the matching canonical record.

## Duplicate semantics

A supplied `idempotency_key` names one exact request body. A repeated key and
body returns the existing result ID and `duplicate: true`. A changed body with
the same key returns HTTP 409. Without a key, the canonical request-body SHA-256
is the key, so identical resubmissions also collapse. Keys and hashes persist
in the existing snapshot. A process lock serializes local intake calls.

This is not a distributed database transaction. Multi-process writers to the
legacy snapshot are not supported; deployment must retain one writer until a
separately reviewed storage migration provides cross-process serialization.
No migration is performed by this change.

## Evidence qualification

Only a record with matching receipt hash, explicit operator-attested provenance,
non-empty raw evidence references and measured outcomes, completed observation
window, allowed tier/classification, and finite positive quality qualifies as
external evidence. A measurement of zero is non-empty measured data. Legacy,
unreferenced, malformed, altered and simulated records are retained but earn no
external closure or evidence weight. References are operator-attested evidence,
not independently verified payment, identity or causal proof.

`DecisionEpisode` remains a read-only projection. It joins packets to ideas,
assessments, structured `critic.v1` findings, validation plans, approvals, grants,
drafts, execution receipts and results by canonical references. Missing stages
are explicit. `loop_closed` means a result was recorded; `externally_closed`
requires qualified external evidence. `shadow_only` is a rehearsal, and
`unverified_result_ids` names retained records that cannot support promotion.
Killed and deferred opportunities remain in the corpus.

## Rollback

Revert the intake/projection change. Existing snapshot records retain additive
fields; older readers ignore them. Do not erase negative outcomes or receipts.
Restoring old promotion logic would again allow unattested records to count as
external evidence and must be reviewed as a safety regression.
