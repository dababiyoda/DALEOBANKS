"""Bounded data-only decoder for WMI's critic.v1 extension of wire 1.1.

Deliberately copied rather than introducing a shared package. The canonical
critic fixtures in both repositories pin parity. No critic output is authority.
"""
from __future__ import annotations
import json
import math
import re
from typing import Any

VERSION = "critic.v1"

PREFIX = VERSION + ":"

MAX_ENVELOPE_BYTES = 48_000

MAX_ITEM_LENGTH = 2_000

MAX_ITEMS = 32

ROLE_CLAIMS = {
    "market_evidence": ["pain", "buyer_and_user", "urgency", "alternatives", "market_size"],
    "unit_economics": [
        "pricing", "acquisition_cost", "gross_margin", "servicing_cost", "churn",
        "cash_conversion_cycle", "capital_requirements", "sensitivity",
    ],
    "distribution": [
        "first_users", "channel_control", "platform_dependency", "trust_barrier",
        "switching_cost", "sales_cycle", "audience_to_buyer_conversion",
    ],
    "legal_regulatory": [
        "regulated_products", "financial_advice", "licensing", "consumer_protection",
        "privacy", "advertising_claims", "jurisdiction",
    ],
    "execution": [
        "capabilities", "dependency_concentration", "permissions", "founder_workload",
        "operational_complexity", "irreversible_commitments", "sequencing",
    ],
    "falsification": [
        "strongest_case_against", "cheapest_disconfirming_test", "kill_evidence",
        "confidence_reducing_evidence", "alternative_explanations",
    ],
}

LIST_FIELDS = frozenset({
    "claims_examined", "evidence_supporting", "evidence_contradicting",
    "missing_evidence", "assumptions", "recommended_tests", "kill_flags",
    "unresolved_disagreements",
})

def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False)

def validate_output(output: dict, expected_role: str | None = None) -> dict:
    """Dependency-light strict validation equivalent to the generated schemas."""
    if not isinstance(output, dict):
        raise ValueError("critic output must be an object")  # noqa: TRY004 - uniform schema errors
    role = output.get("critic_type")
    if (not isinstance(role, str) or role not in ROLE_CLAIMS
            or (expected_role is not None and role != expected_role)):
        raise ValueError("critic role mismatch")
    if set(output) != (LIST_FIELDS | {"schema_version", "critic_type", "status", "severity", "confidence", "domain_findings", "provenance"}):
        raise ValueError("critic fields missing or unknown")
    if output["schema_version"] != VERSION:
        raise ValueError("critic version mismatch")
    if output["status"] not in {"complete", "failed"}:
        raise ValueError("invalid critic status")
    if output["severity"] not in {"low", "medium", "high"}:
        raise ValueError("invalid severity")
    confidence = output["confidence"]
    if (type(confidence) not in (int, float) or not math.isfinite(confidence)
            or not 0 <= confidence <= 1):
        raise ValueError("invalid confidence")
    for key in LIST_FIELDS:
        items = output[key]
        if (not isinstance(items, list) or len(items) > MAX_ITEMS
                or any(not isinstance(x, str) or len(x) > MAX_ITEM_LENGTH for x in items)):
            raise ValueError("invalid critic list")
    findings = output["domain_findings"]
    if (not isinstance(findings, dict) or set(findings) != set(ROLE_CLAIMS[role])
            or any(not isinstance(x, str) or len(x) > MAX_ITEM_LENGTH
                   for x in findings.values())):
        raise ValueError("invalid domain findings")
    provenance = output["provenance"]
    required = {"input_sha256", "prompt_sha256", "method", "evidence_refs",
                "evidence_verified", "execution_authority"}
    if not isinstance(provenance, dict) or set(provenance) != required:
        raise ValueError("invalid provenance")
    if (provenance["method"] != "deterministic"
            or provenance["evidence_verified"] is not False
            or provenance["execution_authority"] is not False):
        raise ValueError("critic cannot certify evidence or grant authority")
    for key in ("input_sha256", "prompt_sha256"):
        if not isinstance(provenance[key], str) or not re.fullmatch(r"[a-f0-9]{64}", provenance[key]):
            raise ValueError("invalid provenance hash")
    refs = provenance["evidence_refs"]
    if (not isinstance(refs, list) or len(refs) > MAX_ITEMS
            or any(not isinstance(x, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", x)
                   for x in refs)):
        raise ValueError("invalid evidence references")
    if len(_canonical(output).encode()) > MAX_ENVELOPE_BYTES:
        raise ValueError("critic envelope too large")
    return output

def decode_findings(reasons: list[str]) -> list[dict]:
    """Strict bounded parser; malformed envelopes are rejected, never interpreted."""
    def unique_object(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate critic field")
            value[key] = item
        return value

    def invalid_constant(_value):
        raise ValueError("non-finite critic number")

    outputs = []
    for reason in reasons:
        if not isinstance(reason, str) or not reason.startswith(PREFIX):
            continue
        if len(reason.encode()) > MAX_ENVELOPE_BYTES + len(PREFIX):
            raise ValueError("critic envelope too large")
        try:
            output = json.loads(reason[len(PREFIX):], object_pairs_hook=unique_object,
                                parse_constant=invalid_constant)
        except (ValueError, RecursionError) as exc:
            raise ValueError("invalid critic JSON") from exc
        outputs.append(validate_output(output))
    if outputs and (len(outputs) != len(ROLE_CLAIMS)
                    or {o["critic_type"] for o in outputs} != set(ROLE_CLAIMS)):
        raise ValueError("required critics missing or duplicated")
    return outputs
