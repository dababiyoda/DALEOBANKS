"""Peer conformance: DALEOBANKS speaks the kernel's isolated identity layer.

Supersedes tests/test_bridge_no_auto_downgrade.py and
tests/test_kernel_transport_identity.py (preserved in git history at a13f279
and f787963). Those tested an independent v1 dev-mode transport that SR-001
abolished; this organ now consumes the canonical kernel boundary only.
"""
import pytest

from identity.pki import CertificateAuthority, RevocationList
from services import bridge_identity
from services.bridge_security import BridgeSecurityError, NonceCache, build_headers, SIGNING_KEY_ENV

BODY = b'{"id":"OPP-CONFORMANCE","schema_version":"1.1"}'


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv(SIGNING_KEY_ENV, "synthetic-conformance-key")


@pytest.fixture(scope="module")
def ca():
    return CertificateAuthority()


def _signed(workload):
    headers = build_headers(BODY, identity="daleobanks", schema_version="1.1")
    return bridge_identity.attach_identity(headers, BODY, workload)


def test_daleobanks_signs_with_its_own_workload_key_and_is_isolated(ca):
    me, _ = ca.issue(bridge_identity.expected_spiffe_id("daleobanks"))
    admitted = bridge_identity.verify_isolated(
        _signed(me), BODY, nonce_cache=NonceCache(), trust_bundle_pem=ca.trust_bundle)
    assert admitted["identity_isolated"] == "true"
    assert admitted["spiffe_id"].endswith("/organ/daleobanks/bridge")


def test_a_wealthmachine_key_cannot_sign_as_daleobanks(ca):
    other, _ = ca.issue(bridge_identity.expected_spiffe_id("wealthmachine"))
    with pytest.raises(BridgeSecurityError, match="may not speak as"):
        _signed(other)


def test_a_revoked_daleobanks_key_is_refused(ca):
    me, issued = ca.issue(bridge_identity.expected_spiffe_id("daleobanks"))
    revoked = RevocationList()
    revoked.revoke(issued.serial, reason="drill")
    with pytest.raises(BridgeSecurityError, match="revoked"):
        bridge_identity.verify_isolated(_signed(me), BODY, nonce_cache=NonceCache(),
                                        trust_bundle_pem=ca.trust_bundle,
                                        revocations=revoked)


def test_shared_key_alone_is_not_isolated(ca):
    headers = build_headers(BODY, identity="daleobanks", schema_version="1.1")
    with pytest.raises(BridgeSecurityError, match="isolated identity required"):
        bridge_identity.verify_isolated(headers, BODY, nonce_cache=NonceCache(),
                                        trust_bundle_pem=ca.trust_bundle)
