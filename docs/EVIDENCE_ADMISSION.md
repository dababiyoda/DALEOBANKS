# Evidence admission and human attestation

Recording an outcome preserves a claim. It does not by itself establish external evidence, reward a strategy, or authorize another action.

`POST /api/validation-results` accepts authenticated `admin` and specifically scoped `evidence_service` roles. Both can preserve positive, negative, mixed, inconclusive and failed outcomes. Only an authenticated admin can send `attest_external_evidence: true`. That explicit request records `operator_evidence_attested`, binding the exact intake hash to the operator. The result stores the receipt hash. An operator name supplied to the Python service, a caller-supplied metadata field, or an evidence service token cannot substitute for that receipt.

## Admission to the external evidence window

A result must have all of these properties to affect evidence metrics, open the internal-expansion gate, or become eligible for a learning update:

- Valid, completed observation windows, an allowed classification and evidence tier, and finite positive quality at most one.
- Nonempty measured outcomes and raw evidence references. A measured count of zero is valid.
- Explicit metadata `mode: "observed"`, `evidence_origin: "external"`, `external: true` and `evidence_verified: true`.
- No recognized contradictory provenance, such as `source: "model"`, `evidence_status: "unverified"`, `self_authored: true`, or a nested provenance claim `external: false` or `verified: false`.
- A matching operator attestation receipt, an unchanged canonical result hash, a matching result receipt, and an intact ledger.

Missing provenance does not imply externality. Lower evidence tiers do not require payment fields, but they still require the operator's review and explicit external provenance.

Example of an operator-reviewed zero-response observation:

```json
{
  "attest_external_evidence": true,
  "opportunity_packet_id": "the-existing-opportunity-id",
  "observation_window_start": "2026-11-01T00:00:00+00:00",
  "observation_window_end": "2026-11-04T00:00:00+00:00",
  "measured_outcomes": {"substantive_replies": 0},
  "raw_evidence_refs": ["capture:the-preserved-observation"],
  "evidence_tier": "observation",
  "evidence_quality": 0.7,
  "result_classification": "negative",
  "metadata": {
    "mode": "observed",
    "evidence_origin": "external",
    "external": true,
    "evidence_verified": true
  }
}
```

The reference is a provenance identifier. Intake does not open it, execute it, or treat its contents as instructions.

## Payment tier

The `payment` tier additionally requires positive, finite `measured_outcomes.revenue_amount`, a positive integer `measured_outcomes.paid_count`, and an uppercase three-letter `measured_outcomes.currency`. The metadata must include a transaction review:

```json
{
  "payment_verification": {
    "status": "settled",
    "method": "operator_transaction_review",
    "verified_by": "the-authenticated-operator-subject",
    "amount": 10.0,
    "count": 1,
    "currency": "USD",
    "receipt_refs": ["capture:the-preserved-transaction-receipt"]
  }
}
```

Amount, count and currency must match the measured outcomes. The verifier must match the recorded operator. Receipt references must be nonempty, distinct and already present in `raw_evidence_refs`. A promise, model consensus, missing review, zero payments, contradictory provenance or an unreferenced receipt cannot earn payment weight. Such a result remains in the corpus as an unverified claim.

This is an explicit human transaction attestation. It is not an independently authenticated payment-provider integration. An operator's false attestation remains outside what these local checks can prove.

## Preservation, closure and learning

| Record | Preserved in episode | Recorded loop closed | Externally closed | Positive learning reward |
| --- | --- | --- | --- | --- |
| Reviewed positive external observation | Yes | Yes | Yes | Only after exact action/arm linkage and constitutional checks |
| Reviewed zero response or negative outcome | Yes | Yes | Yes | No |
| Reviewed failed or inconclusive outcome | Yes | Yes | Yes | No |
| Missing references or contradictory provenance | Yes | Yes | No | No |
| Service observation awaiting human review | Yes | Yes | No | No |
| Shadow or simulated outcome | Yes | Yes | No | No |

An evidence tier measures the strength of contact with reality; it does not make a negative outcome successful. Strategy learning explicitly gives negative, failed and inconclusive outcomes zero positive reward. The evidence-weighted J diagnostic still applies the separate goal-aligned score, evidence-quality multiplier and constitutional gate.

Missing episode stages stay visible even when a result exists. No execution receipt, grant, payment, or external response is invented to fill a gap.

Last-mile `external_execution_prepared` and `external_execution_result` receipts are joined by their execution ID and the canonical grant or draft reference. A prepared attempt without a result has execution state `missing`; a timeout or conflicting result has state `unknown`. Neither becomes a successful external outcome merely because an outer publication wrapper reports a dry run. The episode preserves the raw receipts, reported outcomes and unresolved execution IDs. An unverifiable ledger marks the execution state `unverifiable`.

## Review and replay

Result identity and idempotency remain immutable. An identical submission with the same key returns the existing record; it does not retroactively certify an unreviewed service result. To record later human review, submit a new result with an explicit new key and include the earlier result reference in metadata. The original remains visible. Once an exact intake has a qualified result, another key returns that same canonical result instead of manufacturing another observation.

Historical duplicate records remain visible. The evidence window, tier distribution and evidence quality count each exact intake hash once, using its earliest qualified record. Both that canonical intake time and the observation-window end must lie within the current evidence horizon. A newer duplicate cannot refresh an intake, and first submitting an old observation cannot make it current. Historical observations can still close their original episodes. Learning applies an intake only once per arm, including when restoring older receipts that referred to distinct duplicate result IDs. Metrics report physical records, qualified records, unique external intakes and retained duplicates separately.

Missing, empty, unreadable or nonboolean ledger verification state is unknown constitutional health and has a zero health gate. An empty genesis chain is not affirmative evidence of a healthy operating history. These checks are read-only.

Hash deduplication proves identical intake data, not independent real-world observations. Altered or semantically equivalent reports still require the operator's judgment about provenance and independence.

The intake lock is process-local and the repository's existing snapshot store is retained. Multiple result-writer processes are not a supported durability/concurrency guarantee. Passing offline tests does not prove deployment recovery, real payment authenticity or causal impact.
