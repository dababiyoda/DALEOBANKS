"""DALEOBANKS/WMI HTTP context binding, version 1.

Mirrored byte-for-byte in both repositories and pinned by a parity manifest.
The existing pinned transport still owns HMAC context and durable nonce checks.
This mandatory envelope additionally binds the exact HTTP method/path, body
hash, signature version and trace. It grants no execution authority and does
not enable non-local HTTP transport. Legacy unbound HTTP messages are refused.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time

from adapters import bridge_transport as core

PROTOCOL_VERSION = "daleobanks-wmi-http/1"
SIGNATURE_VERSION = "hmac-sha256/1"
H_PROTOCOL = "X-Protocol-Version"
H_SIGNATURE_VERSION = "X-Signature-Version"
H_BODY = "X-Body-SHA256"
H_SIGNATURE = "X-HTTP-Context-Signature"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_PATH = re.compile(r"/[A-Za-z0-9/._:-]*\Z")


def _key():
    key = core.signing_key()
    if len(key.encode("utf-8")) < 32:
        raise core.BridgeSecurityError("signing configuration requires at least 32 bytes")
    return key.encode("utf-8")


def _lower(headers):
    values = {}
    for key, value in headers.items():
        if not isinstance(key, str):
            raise core.BridgeSecurityError("malformed header name")
        name = key.lower()
        if name in values:
            raise core.BridgeSecurityError("ambiguous duplicate header")
        if not isinstance(value, str):
            raise core.BridgeSecurityError("malformed header value")
        values[name] = value
    return values


def _context(headers, body, method, path):
    lower = _lower(headers)
    def get(name):
        return lower.get(name.lower(), "")
    if method not in ("POST", "GET") or not _PATH.fullmatch(path):
        raise core.BridgeSecurityError("unsupported HTTP method or path")
    if get(H_PROTOCOL) != PROTOCOL_VERSION or get(H_SIGNATURE_VERSION) != SIGNATURE_VERSION:
        raise core.BridgeSecurityError("unsupported HTTP protocol or signature version")
    for field in (core.H_NONCE, core.H_IDEMPOTENCY, core.H_TRACE):
        if not _ID.fullmatch(get(field)):
            raise core.BridgeSecurityError("malformed nonce, idempotency key or trace")
    digest = core.body_digest(body)
    if not re.fullmatch(r"[a-f0-9]{64}", get(H_BODY)) or not hmac.compare_digest(get(H_BODY), digest):
        raise core.BridgeSecurityError("body hash mismatch")
    # The core signature commits sender/recipient/operation/schema/direction/
    # status/request digest. Including it binds both envelopes together.
    return json.dumps([
        PROTOCOL_VERSION, SIGNATURE_VERSION, method, path,
        get(core.H_TIMESTAMP), get(core.H_NONCE), digest,
        get(core.H_IDEMPOTENCY), get(core.H_TRACE), get(core.H_SIGNATURE),
    ], ensure_ascii=True, separators=(",", ":")).encode("utf-8")


def bind_http_headers(headers, body, *, method, path, key=None):
    """Bind an already-signed transport envelope to HTTP context.

    The optional key exists for deterministic negative test vectors only;
    application callers use configured signing material.
    """
    result = dict(headers)
    result.update({H_PROTOCOL: PROTOCOL_VERSION, H_SIGNATURE_VERSION: SIGNATURE_VERSION,
                   H_BODY: core.body_digest(body)})
    secret = _key() if key is None else key.encode("utf-8")
    if len(secret) < 32:
        raise core.BridgeSecurityError("signing configuration requires at least 32 bytes")
    result[H_SIGNATURE] = hmac.new(secret, _context(result, body, method, path), hashlib.sha256).hexdigest()
    return result


def build_http_headers(body, *, method, path, **kwargs):
    _key()  # Refuse weak/missing material before constructing any signature.
    kwargs.setdefault("idempotency_key", secrets.token_hex(16))
    kwargs.setdefault("trace_id", kwargs["idempotency_key"])
    return bind_http_headers(core.build_headers(body, **kwargs), body, method=method, path=path)


def verify_http_headers(headers, body, *, method, path, expected_trace=None, **kwargs):
    lower = _lower(headers)
    context = _context(headers, body, method, path)
    signature = lower.get(H_SIGNATURE.lower(), "")
    expected = hmac.new(_key(), context, hashlib.sha256).hexdigest()
    if not re.fullmatch(r"[a-f0-9]{64}", signature) or not hmac.compare_digest(signature, expected):
        raise core.BridgeSecurityError("HTTP context signature verification failed")
    if expected_trace is not None and lower[core.H_TRACE.lower()] != expected_trace:
        raise core.BridgeSecurityError("response trace mismatch")
    try:
        skew = int(os.getenv("BRIDGE_HTTP_MAX_SKEW_SECONDS", "300"))
        timestamp = int(lower[core.H_TIMESTAMP.lower()])
        valid = 1 <= skew <= core.MAX_SKEW_SECONDS and abs(time.time() - timestamp) <= skew
    except (ValueError, TypeError, KeyError):
        valid = False
    if not valid:
        raise core.BridgeSecurityError("timestamp outside configured HTTP window")
    # Consume durable freshness only after all HTTP-context checks pass.
    return core.verify_headers(headers, body, **kwargs)


def logical_request_digest(body, *, method, path, trace_id):
    """Stable idempotency identity excludes fresh nonce/time, binds HTTP intent."""
    material = [PROTOCOL_VERSION, method, path, trace_id, core.body_digest(body)]
    return core.body_digest(json.dumps(material, separators=(",", ":")).encode())
