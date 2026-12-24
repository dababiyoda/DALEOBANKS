"""
Twitter/X API Client wrapper using Tweepy v2
"""

import asyncio
import threading
from typing import List, Dict, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import tweepy

from config import get_config, subscribe_to_updates
from services.logging_utils import get_logger

logger = get_logger(__name__)

# Write families that change state on the platform outside the publish
# seam. Each needs a write.<family> grant naming the exact tweet or user.
# Raw publication and media upload are governed too, including direct calls.
GOVERNED_WRITE_FAMILIES = frozenset({"create_tweet", "upload_media", "like", "unlike", "repost", "follow", "send_dm"})
RAW_WRITE_METHODS = {
    "create_tweet": ("create_tweet",), "upload_media": ("media_upload",),
    "like": ("like",), "unlike": ("unlike",), "repost": ("retweet",),
    "follow": ("follow_user",), "send_dm": ("send_direct_message", "create_direct_message"),
}
FEATURE_FLAGS = {"create_tweet": None, "upload_media": "ENABLE_MEDIA", "like": "ENABLE_LIKES",
                 "unlike": "ENABLE_LIKES", "repost": "ENABLE_REPOSTS",
                 "follow": "ENABLE_FOLLOWS", "send_dm": "ENABLE_DMS"}

# Returned by _execute_write when authority refuses a governed write, so a
# refusal can never read as the dry-run "success" default.
GATED = object()


# HTTP statuses where the platform's answer is itself proof that the write
# did not take effect. Everything else after dispatch stays "unknown".
_REFUSAL_STATUSES = frozenset({400, 401, 403, 404, 409, 422, 429})


def _definite_refusal_status(exc: Exception) -> Optional[int]:
    """The provider's HTTP status when ``exc`` is a definite 4xx rejection
    from the platform (not a transport timeout, reset or 5xx), else None."""
    if not isinstance(exc, getattr(tweepy, "HTTPException", ())):
        return None
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return status if status in _REFUSAL_STATUSES else None


def _remote_reference(value: Any) -> str | None:
    """Preserve an SDK identifier; never turn missing data into a success ID."""
    if type(value) is int:
        return str(value) if value > 0 else None
    if (not isinstance(value, str) or not value or value != value.strip() or len(value) > 256
            or value.casefold() in {"none", "null", "true", "false", "undefined", "0"}
            or any(ord(char) < 32 for char in value)):
        return None
    return value


@dataclass
class CircuitBreaker:
    failure_count: int = 0
    last_failure_time: Optional[datetime] = None
    failure_threshold: int = 5
    reset_timeout: timedelta = field(default_factory=lambda: timedelta(minutes=5))
    
    def is_open(self) -> bool:
        if self.failure_count < self.failure_threshold:
            return False
        if self.last_failure_time and datetime.now() - self.last_failure_time > self.reset_timeout:
            self.failure_count = 0
            return False
        return True
    
    def record_failure(self):
        self.failure_count += 1
        self.last_failure_time = datetime.now()
    
    def record_success(self):
        self.failure_count = 0
        self.last_failure_time = None

class XClient:
    """Twitter/X API wrapper with rate limiting and circuit breakers"""
    
    def __init__(self):
        self.config = get_config()
        self._transport = None
        self.self_id: Optional[str] = None
        self.circuit_breakers: Dict[str, CircuitBreaker] = {}
        # Track idempotency keys to prevent duplicate writes
        # The key is a tuple of (endpoint, idempotency_key)
        self.idempotency_cache: Dict[tuple[str, str], bool] = {}
        self._initialize_client()
        self._unsubscribe = subscribe_to_updates(self._on_config_update)
        
    def _initialize_client(self):
        """Initialize Tweepy client with credentials"""
        try:
            if not all([
                self.config.X_API_KEY,
                self.config.X_API_SECRET,
                self.config.X_ACCESS_TOKEN,
                self.config.X_ACCESS_SECRET
            ]):
                logger.warning("X API credentials incomplete, running in dry-run mode")
                return
                
            self._transport = tweepy.Client(
                bearer_token=self.config.X_BEARER_TOKEN,
                consumer_key=self.config.X_API_KEY,
                consumer_secret=self.config.X_API_SECRET,
                access_token=self.config.X_ACCESS_TOKEN,
                access_token_secret=self.config.X_ACCESS_SECRET,
                wait_on_rate_limit=False
            )
            
            # Test connection and remember our own account id so ingest
            # jobs can distinguish inbound from outbound events.
            me = self._transport.get_me()
            if me and getattr(me, "data", None):
                self.self_id = str(me.data.id)
            logger.info("X API client initialized successfully")

        except Exception as e:
            logger.error(f"Failed to initialize X client: {e}")
            self._transport = None

    def is_healthy(self) -> bool:
        """Check if client is healthy"""
        return self._transport is not None

    async def verify_credentials(self) -> bool:
        """Verify credentials with a real API call (used by arming preflight)."""
        if not self._transport:
            return False
        try:
            me = await asyncio.to_thread(self._transport.get_me)
            if me and getattr(me, "data", None):
                self.self_id = str(me.data.id)
                return True
            return False
        except Exception as e:
            logger.error(f"Credential verification failed: {e}")
            return False

    async def get_dm_events(
        self,
        max_results: int = 50,
        pagination_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Fetch recent DM events. Read-only, so safe in any LIVE state."""
        if not self._transport:
            return {"events": [], "next_token": None}
        if not self._check_circuit_breaker("get_dm_events"):
            return {"events": [], "next_token": None}
        try:
            kwargs: Dict[str, Any] = {
                "dm_event_fields": ["id", "text", "sender_id", "event_type", "created_at"],
                "max_results": max_results,
            }
            if pagination_token:
                kwargs["pagination_token"] = pagination_token
            response = await asyncio.to_thread(
                self._transport.get_direct_message_events, **kwargs
            )
            events: List[Dict[str, Any]] = []
            for event in (getattr(response, "data", None) or []):
                created_at = getattr(event, "created_at", None)
                events.append({
                    "id": str(event.id),
                    "text": getattr(event, "text", "") or "",
                    "sender_id": str(getattr(event, "sender_id", "") or ""),
                    "event_type": getattr(event, "event_type", "") or "",
                    "created_at": created_at.isoformat() if created_at else None,
                })
            meta = getattr(response, "meta", None) or {}
            self._record_success("get_dm_events")
            return {"events": events, "next_token": meta.get("next_token")}
        except Exception as e:
            logger.error(f"Failed to fetch DM events: {e}")
            self._record_failure("get_dm_events")
            return {"events": [], "next_token": None}
    
    def _check_circuit_breaker(self, endpoint: str) -> bool:
        """Check if circuit breaker allows requests"""
        if endpoint not in self.circuit_breakers:
            self.circuit_breakers[endpoint] = CircuitBreaker()
        
        breaker = self.circuit_breakers[endpoint]
        if breaker.is_open():
            logger.warning(f"Circuit breaker open for {endpoint}")
            return False
        return True
    
    def _record_success(self, endpoint: str):
        """Record successful API call"""
        if endpoint in self.circuit_breakers:
            self.circuit_breakers[endpoint].record_success()
    
    def _record_failure(self, endpoint: str):
        """Record failed API call"""
        if endpoint not in self.circuit_breakers:
            self.circuit_breakers[endpoint] = CircuitBreaker()
        self.circuit_breakers[endpoint].record_failure()

    async def _execute_write(
        self, *, endpoint: str, enabled: bool, default_result: Any, func,
        idempotency_key: str | None = None, timeout: float = 15.0,
        require_live: bool = True, governance: Optional[Dict[str, Any]] = None,
        transport: Any = None,
        **kwargs,
    ) -> Any:
        """One guarded transport attempt. Unknown outcomes consume authority.

        Validation runs inside the worker immediately before the raw call. A
        timeout does not cancel an in-flight remote request; it records unknown,
        disarms, and requires operator reconciliation. There are no write retries.
        """
        from services.ledger import get_ledger, get_kill_switch
        from services.publish_authority import authorize_write, prepared_authority
        from services.execution_scope import payload_hash
        from uuid import uuid4

        ledger = get_ledger()
        gov = governance or {}
        transport = self._transport if transport is None else transport
        execution_id = str(uuid4())
        record = {
            "execution_id": execution_id, "platform": "x", "family": endpoint,
            "capability_grant_id": gov.get("grant_id", ""),
            "resource": gov.get("resource", ""), "target": gov.get("target", ""),
            "account_id": self.self_id or "", "account_lane_id": gov.get("account_lane_id", ""),
            "trace_id": gov.get("trace_id", ""),
            "cost": 0.0, "currency": "USD",
        }
        def receipt(outcome, reason="", result_ref=""):
            try:
                ledger.record("external_execution_result", {**record, "outcome": outcome, "reason": reason, "result_ref": result_ref})
                return True
            except Exception:
                logger.exception("Execution receipt unavailable")
                try:
                    get_kill_switch().set_armed(False, reason="execution_receipt_unavailable")
                except Exception:
                    logger.exception("Disarming after receipt failure failed")
                return False

        # Set when the deadline passes while the transport call may still run. That call holds the authority store, so
        # a revocation can time out behind it; the worker thread then finishes the revocation once the call ends.
        abandoned, revoked = threading.Event(), threading.Event()

        def stop_after_failure(reason):
            # Disarm before a revocation may wait on another in-flight SQLite
            # reservation. Never keep LIVE true while remote outcome is unknown.
            try:
                get_kill_switch().set_armed(False, reason=reason)
            except Exception:
                logger.exception("Could not persist disarm after external execution failure")
            try:
                from db.session import get_db_session
                from services.capability import get_capability_service
                with get_db_session() as session:
                    if gov.get("grant_id"):
                        get_capability_service().revoke(session, gov["grant_id"],
                            revoked_by="system", reason=reason)
                revoked.set()
            except Exception:
                logger.exception("Unknown outcome grant revocation could not be completed")

        def unknown(reason):
            receipt("unknown", reason)
            stop_after_failure("external_outcome_unknown")

        def reject(reason):
            try:
                ledger.record("write_gated", {**record, "reason": reason})
            except Exception:
                logger.exception("Write rejection ledger unavailable")
            receipt("definitely_not_executed", reason)
            return GATED

        def feature_enabled():
            flag = FEATURE_FLAGS.get(endpoint)
            return enabled is True and (flag is None or getattr(self.config, flag, False) is True)

        try:
            record["payload_sha256"] = payload_hash(gov.get("payload"))
        except (TypeError, ValueError):
            return reject("malformed_payload")
        if endpoint not in GOVERNED_WRITE_FAMILIES:
            return reject("unsupported_write_family")
        if not feature_enabled() or self.config.LIVE is not True:
            receipt("definitely_not_executed", "feature_disabled" if not feature_enabled() else "LIVE_false")
            return default_result
        if not transport or self._transport is not transport or not self.self_id or not self._check_circuit_breaker(endpoint):
            return reject("adapter_not_ready")
        if not any(callable(getattr(self._transport, name, None)) for name in RAW_WRITE_METHODS[endpoint]):
            return reject("adapter_method_unavailable")
        key = (endpoint, idempotency_key) if idempotency_key else None
        if key and key in self.idempotency_cache:
            return reject("local_duplicate_attempt")
        # Cache before scheduling: an ambiguous first attempt cannot become a
        # blind retry, even with a different grant in this process.
        if key:
            self.idempotency_cache[key] = True

        def guarded_call():
            if self.config.LIVE is not True or not feature_enabled() or self._transport is not transport or not self.self_id:
                return reject("readiness_changed")
            decision = authorize_write(
                action_type=gov.get("action_type", ""), resource=gov.get("resource", ""),
                target=gov.get("target", ""), payload=gov.get("payload"),
                platform="x", resource_type=gov.get("resource_type", ""),
                grant_id=gov.get("grant_id", ""), account_lane_id=gov.get("account_lane_id", ""),
                account_id=self.self_id, trace_id=gov.get("trace_id", ""),
            )
            if not decision.allowed:
                return reject(decision.reason)
            try:
                ledger.record("external_execution_prepared", record)
            except Exception:
                logger.exception("Execution preparation receipt unavailable; no transport call")
                receipt("definitely_not_executed", "preparation_receipt_unavailable_authority_consumed")
                stop_after_failure("preparation_receipt_unavailable")
                return GATED
            # The reservation shares SQLite serialization with revoke. Keep
            # it through the raw callback, then release it before any refusal
            # or unknown-outcome handler attempts to revoke the grant.
            dispatched = False
            try:
                with prepared_authority(decision) as allowed:
                    if (not allowed or not feature_enabled()
                            or not self._check_circuit_breaker(endpoint)
                            or self._transport is not transport or self.self_id != record["account_id"]):
                        result = GATED
                    else:
                        dispatched = True
                        result = func(**kwargs)
                if result is GATED:
                    stop_after_failure("prepared_authority_changed")
                    return reject("prepared_authority_changed")
                if result is None or result is False or result == "":
                    raise RuntimeError("transport did not establish success")
                data = getattr(result, "data", result)
                if getattr(result, "errors", None) or data is None or data == {}:
                    raise RuntimeError("transport returned errors or an empty acknowledgment")
                expected = {"like": ("liked", True), "unlike": ("liked", False),
                            "repost": ("retweeted", True), "follow": ("following", True)}.get(endpoint)
                result_ref = ""
                if expected:
                    if not isinstance(data, dict) or data.get(expected[0]) is not expected[1]:
                        raise RuntimeError("transport did not explicitly confirm the requested effect")
                elif endpoint == "send_dm":
                    reference = (data.get("dm_event_id") or data.get("id") if isinstance(data, dict)
                                 else getattr(data, "id", None))
                    result_ref = _remote_reference(reference)
                    if result_ref is None:
                        raise RuntimeError("transport did not return a valid DM event reference")
                else:
                    result_ref = _remote_reference(result)
                    if result_ref is None:
                        raise RuntimeError("transport did not return a valid publication or media reference")
                self._record_success(endpoint)
                if not receipt("succeeded", result_ref=result_ref):
                    unknown("execution_receipt_unavailable_after_transport")
                    return GATED
                return result
            except Exception as exc:
                self._record_failure(endpoint)
                status = _definite_refusal_status(exc) if dispatched else None
                if status is not None:
                    # The platform answered with a definite rejection: nothing
                    # was created. Record that distinctly from an unknown
                    # outcome; the safety response is unchanged (disarm, spend
                    # the grant, never retry).
                    receipt("refused", f"provider_http_{status}")
                    stop_after_failure("provider_refused")
                elif dispatched:
                    unknown(type(exc).__name__)
                else:
                    receipt("definitely_not_executed", "execution_reservation_unavailable_authority_consumed")
                    stop_after_failure("execution_reservation_unavailable")
                return GATED

        def attempt():
            try:
                return guarded_call()
            finally:
                if abandoned.is_set() and not revoked.is_set():
                    stop_after_failure("external_outcome_unknown")

        try:
            return await asyncio.wait_for(asyncio.to_thread(attempt), timeout=timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            abandoned.set()
            await asyncio.to_thread(unknown, "timeout_or_cancellation")
            return GATED

    async def create_tweet(
        self, text: str, quote_tweet_id: Optional[str] = None,
        in_reply_to: Optional[str] = None, media_ids: Optional[List[str]] = None,
        *, idempotency_key: str | None = None, capability_grant_id: str = "",
        draft_id: str = "", account_lane_id: str = "", trace_id: str = "",
        kind: str | None = None,
    ) -> Optional[str]:
        """Publish the complete exact payload, including direct adapter calls."""
        from services.publish_authority import PUBLISH_ACTION, publish_payload
        actual_kind = kind or ("reply" if in_reply_to else "quote" if quote_tweet_id else "post")
        try:
            payload = publish_payload(text, kind=actual_kind, in_reply_to=in_reply_to,
                                      quote_to=quote_tweet_id, media_ids=media_ids)
        except (ValueError, TypeError):
            return None
        api_kwargs: Dict[str, Any] = {"text": text}
        if quote_tweet_id:
            api_kwargs["quote_tweet_id"] = quote_tweet_id
        if in_reply_to:
            api_kwargs["in_reply_to_tweet_id"] = in_reply_to
        if media_ids:
            api_kwargs["media_ids"] = list(media_ids)
        transport = self._transport

        def _call():
            response = transport.create_tweet(**api_kwargs)
            return _remote_reference(response.data["id"])

        result = await self._execute_write(
            endpoint="create_tweet", enabled=True, default_result="dry_run_tweet_id",
            func=_call, idempotency_key=idempotency_key, transport=transport,
            governance={"action_type": PUBLISH_ACTION, "resource": draft_id,
                        "resource_type": "media_draft", "target": in_reply_to or quote_tweet_id or self.self_id,
                        "payload": payload, "grant_id": capability_grant_id,
                        "account_lane_id": account_lane_id, "trace_id": trace_id},
        )
        return None if result is GATED else result

    async def like(self, tweet_id: str, *, capability_grant_id: Optional[str] = None,
                   account_lane_id: str = "", trace_id: str = "") -> bool:
        """Like a tweet"""
        endpoint = "like"
        transport = self._transport
        
        def _call():
            return transport.like(tweet_id)

        result = await self._execute_write(
            endpoint=endpoint,
            enabled=self.config.ENABLE_LIKES,
            default_result=False,
            func=_call, transport=transport,
            governance={"action_type": f"write.{endpoint}", "resource": tweet_id,
                        "resource_type": "tweet", "target": tweet_id,
                        "payload": {"action": endpoint, "target": tweet_id, "text": ""},
                        "grant_id": capability_grant_id or "", "account_lane_id": account_lane_id, "trace_id": trace_id},
        )
        return result is not GATED and bool(result)

    async def send_dm(self, user_id: str, text: str, *, capability_grant_id: Optional[str] = None,
                      account_lane_id: str = "", trace_id: str = "") -> bool:
        """Send a direct message (DM) to a user.

        This helper wraps the Twitter/X DM endpoint and respects the
        configuration toggles. When LIVE mode is disabled or DMs are
        explicitly disabled via the configuration, the method logs a dry
        run and returns immediately. Circuit breakers are used to avoid
        hammering the API on repeated failures.

        Args:
            user_id: The target user's numerical ID.
            text: The message to send.

        Returns:
            True only when the guarded transport established success.
            Dry runs and rejected calls return False.
        """
        endpoint = "send_dm"
        transport = self._transport

        # Compose a function to send the DM using whatever API is available
        def _call():
            if hasattr(transport, "send_direct_message"):
                return transport.send_direct_message(recipient_id=user_id, text=text)
            elif hasattr(transport, "create_direct_message"):
                return transport.create_direct_message(recipient_id=user_id, text=text)
            else:
                raise RuntimeError("DM API not available on Tweepy client")

        result = await self._execute_write(
            endpoint=endpoint,
            enabled=self.config.ENABLE_DMS,
            default_result=False,
            func=_call, transport=transport,
            governance={"action_type": f"write.{endpoint}", "resource": user_id,
                        "resource_type": "user", "target": user_id,
                        "payload": {"action": endpoint, "target": user_id, "text": text},
                        "grant_id": capability_grant_id or "", "account_lane_id": account_lane_id, "trace_id": trace_id},
        )
        return result is not GATED and bool(result)

    async def upload_media(self, media_path: str, media_type: str = "image", *,
                           capability_grant_id: str = "", account_lane_id: str = "",
                           trace_id: str = "") -> Optional[str]:
        """Upload one immutable byte snapshot under a separate exact grant.

        Automatic upload-plus-publish is not one action. The returned media ID
        must be included in a separately approved publication payload.
        """
        import hashlib
        import io
        from pathlib import Path
        if self.config.LIVE is not True or self.config.ENABLE_MEDIA is not True:
            return "dry_run_media_id"
        if not self._transport or not hasattr(self._transport, "media_upload"):
            return None
        try:
            path = Path(media_path).resolve(strict=True)
            # Bound allocation. Never hash one file and then ask the transport
            # to reopen a mutable path with different bytes.
            with path.open("rb") as source:
                body = source.read(25 * 1024 * 1024 + 1)
            if not body or len(body) > 25 * 1024 * 1024 or media_type not in {"image", "video"}:
                return None
        except (OSError, ValueError):
            return None
        category = "tweet_video" if media_type == "video" else "tweet_image"
        payload = {"action": "upload_media", "media_sha256": hashlib.sha256(body).hexdigest(),
                   "media_type": media_type, "media_category": category, "bytes": len(body)}
        transport = self._transport

        def _call():
            response = transport.media_upload(filename=path.name, file=io.BytesIO(body),
                                                    media_category=category)
            media_id = getattr(response, "media_id_string", None) or getattr(response, "media_id", None)
            return _remote_reference(media_id)

        result = await self._execute_write(
            endpoint="upload_media", enabled=self.config.ENABLE_MEDIA,
            default_result="dry_run_media_id", func=_call, transport=transport,
            governance={"action_type": "write.upload_media", "resource": str(path),
                        "resource_type": "media_file", "target": self.self_id,
                        "payload": payload, "grant_id": capability_grant_id,
                        "account_lane_id": account_lane_id, "trace_id": trace_id},
        )
        return None if result is GATED or result is None else str(result)

    async def unlike(self, tweet_id: str, *, capability_grant_id: Optional[str] = None,
                   account_lane_id: str = "", trace_id: str = "") -> bool:
        """Unlike a tweet"""
        endpoint = "unlike"
        transport = self._transport
        # Compose function to perform the unlike
        def _call():
            return transport.unlike(tweet_id)

        result = await self._execute_write(
            endpoint=endpoint,
            enabled=True,
            default_result=False,
            func=_call, transport=transport,
            governance={"action_type": f"write.{endpoint}", "resource": tweet_id,
                        "resource_type": "tweet", "target": tweet_id,
                        "payload": {"action": endpoint, "target": tweet_id, "text": ""},
                        "grant_id": capability_grant_id or "", "account_lane_id": account_lane_id, "trace_id": trace_id},
        )
        return result is not GATED and bool(result)
    
    async def repost(self, tweet_id: str, *, capability_grant_id: Optional[str] = None,
                   account_lane_id: str = "", trace_id: str = "") -> bool:
        """Repost (retweet) a tweet"""
        endpoint = "repost"
        transport = self._transport
        # Compose function to perform the retweet
        def _call():
            return transport.retweet(tweet_id)

        result = await self._execute_write(
            endpoint=endpoint,
            enabled=self.config.ENABLE_REPOSTS,
            default_result=False,
            func=_call, transport=transport,
            governance={"action_type": f"write.{endpoint}", "resource": tweet_id,
                        "resource_type": "tweet", "target": tweet_id,
                        "payload": {"action": endpoint, "target": tweet_id, "text": ""},
                        "grant_id": capability_grant_id or "", "account_lane_id": account_lane_id, "trace_id": trace_id},
        )
        return result is not GATED and bool(result)
    
    async def follow(self, user_id: str, *, capability_grant_id: Optional[str] = None,
                   account_lane_id: str = "", trace_id: str = "") -> bool:
        """Follow a user"""
        endpoint = "follow"
        transport = self._transport
        # Compose function to perform the follow
        def _call():
            return transport.follow_user(user_id)

        result = await self._execute_write(
            endpoint=endpoint,
            enabled=self.config.ENABLE_FOLLOWS,
            default_result=False,
            func=_call, transport=transport,
            governance={"action_type": f"write.{endpoint}", "resource": user_id,
                        "resource_type": "user", "target": user_id,
                        "payload": {"action": endpoint, "target": user_id, "text": ""},
                        "grant_id": capability_grant_id or "", "account_lane_id": account_lane_id, "trace_id": trace_id},
        )
        return result is not GATED and bool(result)

    def _on_config_update(self, cfg, changes: Dict[str, Any]) -> None:
        if "LIVE" in changes and not cfg.LIVE:
            # Preserve attempted IDs across pause: rearming is not permission
            # to repeat an operation whose remote outcome may be unknown.
            logger.info("XClient observed LIVE toggle -> paused writes")

    def __del__(self):  # pragma: no cover - defensive cleanup
        unsubscribe = getattr(self, "_unsubscribe", None)
        if callable(unsubscribe):
            try:
                unsubscribe()
            except Exception:
                pass
    
    async def search_recent(self, query: str, max_results: int = 10) -> List[Dict[str, Any]]:
        """Search recent tweets"""
        endpoint = "search"
        
        if not self._transport or not self._check_circuit_breaker(endpoint):
            return []
        
        try:
            def _search():
                return list(
                    tweepy.Paginator(
                        self._transport.search_recent_tweets,
                        query=query,
                        max_results=max_results,
                        tweet_fields=["public_metrics", "created_at", "author_id"],
                    ).flatten(limit=max_results)
                )

            tweets = await asyncio.to_thread(_search)

            results = []
            for tweet in tweets:
                results.append(
                    {
                        "id": tweet.id,
                        "text": tweet.text,
                        "author_id": tweet.author_id,
                        "created_at": tweet.created_at,
                        "public_metrics": tweet.public_metrics,
                    }
                )
            
            self._record_success(endpoint)
            return results
            
        except Exception as e:
            logger.error(f"Failed to search tweets: {e}")
            self._record_failure(endpoint)
            return []
    
    async def get_mentions(self, since_id: Optional[str] = None, max_results: int = 20) -> List[Dict[str, Any]]:
        """Get mentions of the authenticated user"""
        endpoint = "mentions"

        if not self._transport or not self._check_circuit_breaker(endpoint):
            return []

        try:
            kwargs = {
                "tweet_fields": ["public_metrics", "created_at", "author_id"],
                "max_results": max(5, min(100, max_results)),
            }
            if since_id:
                kwargs["since_id"] = since_id

            mentions = await asyncio.to_thread(self._transport.get_mentions, **kwargs)

            results = []
            if mentions.data:
                for tweet in mentions.data:
                    results.append({
                        "id": tweet.id,
                        "text": tweet.text,
                        "author_id": tweet.author_id,
                        "created_at": tweet.created_at,
                        "public_metrics": tweet.public_metrics
                    })
            
            self._record_success(endpoint)
            return results

        except Exception as e:
            logger.error(f"Failed to get mentions: {e}")
            self._record_failure(endpoint)
            return []

    async def get_home_timeline(
        self,
        *,
        pagination_token: Optional[str] = None,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """Fetch the authenticated user's home timeline."""

        endpoint = "home_timeline"

        if not self._transport or not self._check_circuit_breaker(endpoint):
            return {"items": []}

        try:
            def _call():
                kwargs = {
                    "tweet_fields": ["public_metrics", "created_at", "author_id"],
                    "max_results": max(5, min(100, limit)),
                }
                if pagination_token:
                    kwargs["pagination_token"] = pagination_token
                return self._transport.get_home_timeline(**kwargs)

            response = await asyncio.to_thread(_call)

            items: List[Dict[str, Any]] = []
            next_token: Optional[str] = None
            rate_limit = None

            if hasattr(response, "data") and response.data:
                for tweet in response.data:
                    items.append(
                        {
                            "id": getattr(tweet, "id", None),
                            "text": getattr(tweet, "text", ""),
                            "author_id": getattr(tweet, "author_id", None),
                            "created_at": getattr(tweet, "created_at", None),
                            "public_metrics": getattr(tweet, "public_metrics", {}),
                        }
                    )
            elif isinstance(response, list):
                for tweet in response[:limit]:
                    if isinstance(tweet, dict):
                        items.append(tweet)

            meta = getattr(response, "meta", None)
            if isinstance(meta, dict):
                next_token = meta.get("next_token")
                rate_limit = meta.get("result_count")
            elif hasattr(response, "next_token"):
                next_token = getattr(response, "next_token")

            self._record_success(endpoint)
            result: Dict[str, Any] = {"items": items}
            if next_token:
                result["next_token"] = next_token
            if rate_limit is not None:
                result["rate_limit"] = {"remaining": rate_limit}
            return result

        except Exception as e:
            logger.error(f"Failed to get home timeline: {e}")
            self._record_failure(endpoint)
            return {"items": []}

    async def get_trending_topics(
        self,
        *,
        woeid: int = 1,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        """Retrieve trending topics for a given WOEID."""

        endpoint = "trends"

        if not self._transport or not self._check_circuit_breaker(endpoint):
            return []

        try:
            def _call():
                if hasattr(self._transport, "get_place_trends"):
                    return self._transport.get_place_trends(id=woeid)
                if hasattr(self._transport, "get_trending_topics"):
                    return self._transport.get_trending_topics(woeid=woeid)
                return None

            response = await asyncio.to_thread(_call)

            topics: List[Dict[str, Any]] = []
            if isinstance(response, list) and response:
                # v1.1 style response: list with first element containing "trends"
                first = response[0]
                if isinstance(first, dict):
                    trends = first.get("trends", [])
                    if isinstance(trends, list):
                        topics = [self._normalize_trend(item) for item in trends[:limit]]
            elif isinstance(response, dict):
                raw = response.get("trends") or response.get("data") or []
                if isinstance(raw, list):
                    topics = [self._normalize_trend(item) for item in raw[:limit]]

            self._record_success(endpoint)
            return [topic for topic in topics if topic]

        except Exception as e:
            logger.error(f"Failed to get trending topics: {e}")
            self._record_failure(endpoint)
            return []

    def _normalize_trend(self, item: Any) -> Optional[Dict[str, Any]]:
        if isinstance(item, dict):
            name = item.get("name") or item.get("topic")
            if not name:
                return None
            return {
                "name": name,
                "tweet_volume": item.get("tweet_volume"),
                "url": item.get("url"),
                "promoted_content": item.get("promoted_content"),
            }
        if isinstance(item, str):
            return {"name": item}
        return None
    
    async def get_follower_count(self) -> Optional[int]:
        """Return our follower count as measured by the X API, or None.

        None means "not measured" (no client, open breaker, API error or a
        response without public metrics). Callers must not substitute a
        default for it.
        """
        endpoint = "get_me"
        if not self.client or not self._check_circuit_breaker(endpoint):
            return None
        try:
            me = await asyncio.to_thread(self.client.get_me, user_fields=["public_metrics"])
            data = getattr(me, "data", None)
            metrics = getattr(data, "public_metrics", None) if data is not None else None
            count = metrics.get("followers_count") if isinstance(metrics, dict) else None
            self._record_success(endpoint)
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                return None
            return count
        except Exception as e:
            logger.error(f"Failed to get follower count: {e}")
            self._record_failure(endpoint)
            return None

    async def metrics_for(self, tweet_ids: List[str]) -> Dict[str, Dict[str, int]]:
        """Get metrics for specific tweets"""
        endpoint = "metrics"
        
        if not self._transport or not self._check_circuit_breaker(endpoint):
            return {}
        
        try:
            tweets = await asyncio.to_thread(
                self._transport.get_tweets,
                ids=tweet_ids,
                tweet_fields=["public_metrics"],
            )
            
            metrics = {}
            if tweets.data:
                for tweet in tweets.data:
                    metrics[tweet.id] = tweet.public_metrics
            
            self._record_success(endpoint)
            return metrics
            
        except Exception as e:
            logger.error(f"Failed to get metrics: {e}")
            self._record_failure(endpoint)
            return {}
