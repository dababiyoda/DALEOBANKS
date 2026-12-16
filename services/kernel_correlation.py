"""What DALEOBANKS records so a separate observer can reconcile its work with the Kernel (UNIIMENTE E.G5).

The Kernel's GREG asks DALEOBANKS, in DALEOBANKS's own interpreter, to check a prepared draft and to attempt a
publish through ``BaseSocialClient.publish``. The Kernel keeps its own receipt of each request. This module makes
DALEOBANKS's own hash-chained decision ledger hold the matching half, so the two records are independent
observations of one operation that a third process can compare:

* ``content_verified``: the prepared content (its sha256 and length) and what DALEOBANKS's EthicsGuard, Critic and
  PromptFirewall said about it. A verified draft is not an approved one and not a published one.
* ``publish_attempt`` / ``publish_gated`` / ``external_execution_result`` / ``publish_result`` (written by
  ``services.social_base``) carry one ``attempt_id`` per publish call, the content sha256, the DALEOBANKS grant
  reference when one was given, and the Kernel correlation below. ``publish_result`` says what the provider gave
  back (an identifier, or nothing for a dry run) and that no read-back verified a publication.

The Kernel correlation (``greg_mission``, ``greg_grant``) is recorded, never trusted: it authorizes nothing here.
DALEOBANKS's own grant, kill switch and rate governor still decide; they can only narrow what the Kernel grant
permits. A malformed reference is dropped and the drop is recorded, so a forged or oversized field cannot ride
into the ledger as if it were a correlation.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Mapping, Optional

KERNEL_FIELDS = ("greg_mission", "greg_grant")
CORRELATION_SCHEMA = "daleobanks.kernel-correlation/1"
_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@+=-]{0,255}")


def kernel_correlation(metadata: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """The Kernel mission and Gate grant a caller named, for correlation only.

    Only well-formed references are kept. Anything else named under these keys is reported in
    ``correlation_dropped`` instead, so the ledger shows that a reference was offered and refused."""
    kept: Dict[str, Any] = {}
    dropped = []
    for key in KERNEL_FIELDS:
        if not metadata or key not in metadata:
            continue
        value = metadata[key]
        if isinstance(value, str) and _REFERENCE.fullmatch(value):
            kept[key] = value
        else:
            dropped.append(key)
    if kept or dropped:
        kept["correlation_schema"] = CORRELATION_SCHEMA
    if dropped:
        kept["correlation_dropped"] = dropped
    return kept


def verify_prepared_content(content: str, *, content_type: str = "reply",
                            metadata: Optional[Mapping[str, Any]] = None, ledger: Any = None) -> Dict[str, Any]:
    """Run DALEOBANKS's content checks on a prepared draft and record what they found.

    Returns the checks in the shape callers already read (``ethics``, ``critic``, ``firewall``) and the ledger
    entry (``content_verified``) that now holds them. The verdict is DALEOBANKS's content checks only; it is not
    an approval to publish, which only a DALEOBANKS grant for this exact draft can give."""
    from services.critic import Critic
    from services.ethics_guard import EthicsGuard
    from services.ledger import get_ledger
    from services.prompt_firewall import PromptFirewall
    from services.publish_authority import content_sha256

    if not isinstance(content, str):
        raise TypeError("prepared content must be text")
    ethics = EthicsGuard().validate_text(content)
    critic = Critic().analyze_quality(content, content_type=content_type)
    firewall = PromptFirewall().scan(content)
    risk = float(firewall.get("risk", 0) or 0)
    passed = bool(ethics.approved) and not critic.blocking_issues and risk < 0.5
    out = {
        "ethics": {"approved": ethics.approved, "reasons": ethics.reasons, "uncertainty": ethics.uncertainty_score},
        "critic": {"blocking_issues": critic.blocking_issues, "quality_score": critic.quality_score},
        "firewall": firewall,
    }
    entry = (ledger or get_ledger()).record("content_verified", {
        "content_sha256": content_sha256(content),
        "chars": len(content),
        "content_type": content_type,
        "checks_passed": passed,
        "ethics_approved": bool(ethics.approved),
        "critic_blocking_issues": list(critic.blocking_issues),
        "firewall_risk": risk,
        "meaning": "DALEOBANKS content checks only; not an approval, not a publication",
        **kernel_correlation(metadata),
    })
    out["content_verified"] = {"seq": entry["seq"], "hash": entry["hash"], "checks_passed": passed}
    return out


__all__ = ["CORRELATION_SCHEMA", "KERNEL_FIELDS", "kernel_correlation", "verify_prepared_content"]
