"""Common utilities for multi-platform social clients.

``BaseSocialClient.publish`` logs preparation and keeps unimplemented adapters
inert. The supported X transport validates exact authority immediately before
its raw side effect. New live adapters require an explicit reviewed boundary;
inheriting this class or possessing credentials grants no execution authority.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional
import uuid

from services.ledger import get_kill_switch, get_ledger
from services.logging_utils import get_logger

logger = get_logger(__name__)


@dataclass
class SocialPostResult:
    """Normalized response from a social platform write."""

    platform: str
    post_id: str
    dry_run: bool
    meta: Optional[Dict[str, Any]] = None


def dry_run_identifier(platform: str, kind: str = "post") -> str:
    """Return a deterministic-looking identifier for dry run writes."""

    return f"{platform}:{kind}/md_dry_{uuid.uuid4().hex[:8]}"


class BaseSocialClient:
    """Interface and helpers for social network adapters."""

    platform: str = "base"
    supports_live: bool = False
    authority_at_transport: bool = False
    account_id: str = ""

    def __init__(self, *, enabled: bool, live: bool) -> None:
        self.enabled = enabled
        self.live = live

    def set_live(self, live: bool) -> None:
        """Update the live flag for the adapter."""

        self.live = live

    async def publish(
        self, *, content: str, kind: str = "post", in_reply_to: Optional[str] = None,
        quote_to: Optional[str] = None, intensity: int = 1,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> SocialPostResult:
        """Preparation wrapper; supported raw transports revalidate at last mile.

        Inert adapters do not consume authority. Generic adapters are inert until
        explicitly implemented and registered; X validates again in its raw API
        wrapper, so calling _publish_impl directly cannot skip its grant check.
        """
        from config import get_config
        from services.publish_authority import authorize_publish, content_sha256
        ledger = get_ledger()
        meta = metadata or {}
        def disarm(reason):
            try:
                get_kill_switch().set_armed(False, reason=reason)
            except Exception:
                logger.exception("Publication safety disarm receipt unavailable")

        from services.kernel_correlation import kernel_correlation
        # One attempt identity joins this call's attempt, refusal, unknown outcome and result entries, so a
        # separate observer can match them to each other and to the Kernel receipt that asked for the publish.
        # The Kernel references are recorded, never trusted (services.kernel_correlation).
        attempt = {"attempt_id": str(uuid.uuid4()), "content_sha256": content_sha256(content),
                   "capability_grant_id": meta.get("capability_grant_id", ""), **kernel_correlation(meta)}
        try:
            ledger.record("publish_attempt", {"platform": self.platform, "kind": kind,
                          "live": self.live, "chars": len(content), **attempt})
        except Exception:
            logger.exception("Publication attempt ledger unavailable")
            disarm("publication_attempt_receipt_unavailable")
            return await self._dry_run(kind=kind, metadata=metadata)
        result = None
        reason = ""
        outcome_unknown = False
        if self.enabled is not True or self.live is not True or get_config().LIVE is not True or get_kill_switch().armed is not True:
            reason = "disarmed_or_disabled"
        elif self.supports_live is not True:
            reason = "adapter_not_implemented"
        elif meta.get("media"):
            # A file upload is a separate consequential action. Freeze the
            # returned media ID in a new post approval; never bundle implicitly.
            reason = "media_upload_requires_separate_approval"
        elif self.authority_at_transport is not True:
            decision = authorize_publish(
                platform=self.platform, kind=kind, content=content, metadata=metadata,
                account_id=self.account_id, in_reply_to=in_reply_to, quote_to=quote_to,
            )
            if not decision.allowed:
                reason = decision.reason
        if reason:
            try:
                ledger.record("publish_gated", {"platform": self.platform, "kind": kind,
                              "reason": reason, **attempt})
            except Exception:
                logger.exception("Publication refusal receipt unavailable")
                disarm("publication_refusal_receipt_unavailable")
            result = await self._dry_run(kind=kind, metadata=metadata)
        else:
            try:
                result = await self._publish_impl(content=content, kind=kind,
                    in_reply_to=in_reply_to, quote_to=quote_to, intensity=intensity, metadata=metadata)
            except Exception:
                logger.exception("Publication outcome unknown")
                outcome_unknown = True
                disarm("publication_outcome_unknown")
                try:
                    ledger.record("external_execution_result", {"outcome": "unknown",
                                  "trace_id": meta.get("trace_id", ""), "platform": self.platform, **attempt})
                except Exception:
                    logger.exception("Publication unknown-outcome receipt unavailable")
                result = await self._dry_run(kind=kind, metadata={**meta, "outcome": "unknown"})
        try:
            # What the provider gave back is an acknowledgment at most: an identifier, never proof that the
            # post exists or was seen. No platform read-back runs here, so nothing is recorded as verified.
            ledger.record("publish_result", {"platform": result.platform, "kind": kind,
                          "post_id": result.post_id, "dry_run": result.dry_run,
                          "acknowledgment": ("unknown_outcome" if outcome_unknown else "none_dry_run"
                                             if result.dry_run else "provider_identifier"),
                          "publication_verified": False,
                          # joined to its attempt by attempt_id; the grant reference stays on the attempt, so a
                          # DecisionEpisode does not count this result as a second executed action
                          **{k: v for k, v in attempt.items() if k != "capability_grant_id"}})
        except Exception:
            logger.exception("Publication result receipt unavailable")
            disarm("publication_result_receipt_unavailable")
            result.meta = {**(result.meta or {}), "receipt_status": "unavailable"}
        return result

    async def _publish_impl(
        self,
        *,
        content: str,
        kind: str = "post",
        in_reply_to: Optional[str] = None,
        quote_to: Optional[str] = None,
        intensity: int = 1,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> SocialPostResult:
        raise NotImplementedError

    async def _dry_run(
        self,
        *,
        kind: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> SocialPostResult:
        post_id = dry_run_identifier(self.platform, kind)
        logger.info("DRY RUN - %s would create %s", self.platform, kind)
        return SocialPostResult(platform=self.platform, post_id=post_id, dry_run=True, meta=metadata)


__all__ = ["BaseSocialClient", "SocialPostResult", "dry_run_identifier"]
