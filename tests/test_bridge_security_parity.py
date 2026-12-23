"""The shared kernel transport still fails closed when used from this organ.

`services/bridge_security.py` re-exports the kernel's `adapters/bridge_transport.py`. These tests pin
what this organ depends on, so a changed kernel pin cannot quietly loosen it
(FOUNDER-RULING-2026-08-22).
"""
from __future__ import annotations

import pytest

from services import bridge_security as bs

BODY = b'{"a":1}'


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv(bs.SIGNING_KEY_ENV, raising=False)
    monkeypatch.delenv("UNIIMENTE_BRIDGE_DEV_UNSIGNED", raising=False)


def _signed(monkeypatch):
    monkeypatch.setenv(bs.SIGNING_KEY_ENV, "k" * 32)
    return bs.build_headers(BODY, identity="daleobanks", schema_version="1.1")


def _verify(headers, body=BODY):
    return bs.verify_headers(headers, body, nonce_cache=bs.NonceCache())


def test_a_missing_key_or_signature_is_refused(monkeypatch):
    with pytest.raises(bs.BridgeSecurityError):
        _verify({"X-Service-Identity": "daleobanks"})
    headers = _signed(monkeypatch)
    headers.pop("X-Signature")
    with pytest.raises(bs.BridgeSecurityError):
        _verify(headers)


def test_a_valid_message_verifies_and_an_altered_one_does_not(monkeypatch):
    headers = _signed(monkeypatch)
    assert _verify(headers)["identity"] == "daleobanks"
    with pytest.raises(bs.BridgeSecurityError):
        _verify(headers, b'{"a":2}')


def test_a_shared_key_is_never_reported_as_isolated_identity(monkeypatch):
    """Everyone who can check an HMAC can also forge one."""
    assert _verify(_signed(monkeypatch))["identity_isolated"] == "false"
