"""Exact human pricing attestation for the currently zero-cost-only adapters.

The application cannot discover a provider account's marginal billing terms.
Unknown cost is therefore unavailable readiness. A human may attest zero
incremental cost in the same immutable approval as the action. This is explicit
operator evidence, not automated verification or a fabricated free API claim.
"""
from datetime import datetime, UTC

from services.execution_scope import finite_cost

FIELDS = {"schema_version", "platform", "action_type", "account_id", "currency",
          "incremental_cost_ceiling", "pricing_reference", "valid_until"}


def validate_zero_cost_attestation(approval, scope):
    value = (approval.payload or {}).get("cost_attestation")
    if not isinstance(value, dict) or set(value) != FIELDS:
        raise ValueError("cost_attestation_missing_or_invalid")
    if value["schema_version"] != "provider-cost.v1":
        raise ValueError("cost_attestation_version_unknown")
    for name in ("platform", "action_type", "account_id", "currency"):
        if value[name] != getattr(scope, name):
            raise ValueError("cost_attestation_scope_mismatch")
    reference = value["pricing_reference"]
    if not isinstance(reference, str) or not reference.strip() or len(reference) > 2048:
        raise ValueError("cost_attestation_reference_missing")
    if finite_cost(value["incremental_cost_ceiling"]) != 0:
        raise ValueError("nonzero_provider_cost_transport_unimplemented")
    try:
        if not isinstance(value["valid_until"], str):
            raise ValueError("date must be text")
        end = datetime.fromisoformat(value["valid_until"].replace("Z", "+00:00"))
        if end.tzinfo is None or end < scope.end or end <= datetime.now(UTC):
            raise ValueError("attestation does not cover execution")
    except (ValueError, TypeError) as exc:
        raise ValueError("cost_attestation_expired_or_insufficient") from exc
    return value
