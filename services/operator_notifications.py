"""Notification transport for the operator line (SMS via Twilio).

`services/operator_line.py` is the public facade; this module owns the
wire-level concerns — is SMS configured, sending a message, and validating
inbound webhook signatures — so the command logic never touches transport
details.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from typing import Dict

from services.logging_utils import get_logger

logger = get_logger(__name__)


def sms_configured() -> bool:
    return all(
        os.getenv(var)
        for var in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM", "OPERATOR_PHONE")
    )


def send_sms(body: str) -> bool:
    """No standing SMS authority or billing. Prepare in the dashboard instead.

    Exact payload, account, recipient and worst-case provider cost require a
    dedicated approved transport. That implementation is intentionally absent.
    Configured Twilio credentials do not authorize an external notification.
    """
    from services.ledger import get_ledger
    try:
        get_ledger().record("external_transport_blocked", {
            "transport": "twilio_sms", "reason": "cost_scoped_transport_unimplemented",
            "payload_sha256": hashlib.sha256(body.encode()).hexdigest(),
        })
    except Exception:
        logger.exception("SMS refusal could not be ledgered")
    return False


def validate_twilio_signature(url: str, params: Dict[str, str], signature: str) -> bool:
    """Validate Twilio's X-Twilio-Signature header (HMAC-SHA1 over the URL
    plus sorted POST params, keyed by the auth token)."""
    token = os.getenv("TWILIO_AUTH_TOKEN", "")
    if not token or not signature:
        return False
    payload = url + "".join(key + params[key] for key in sorted(params))
    digest = hmac.new(token.encode(), payload.encode("utf-8"), hashlib.sha1).digest()
    expected = base64.b64encode(digest).decode()
    return hmac.compare_digest(expected, signature)


__all__ = ["sms_configured", "send_sms", "validate_twilio_signature"]
