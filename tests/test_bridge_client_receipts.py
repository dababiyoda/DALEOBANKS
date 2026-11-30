"""Signed assessments must remain attributable and status-bound at the consumer."""
import json

import pytest

from services.bridge_http import build_http_headers
from services.bridge_security import BridgeSecurityError, body_digest
from services.venture_protocol import packet_to_wire
from tests.bridge_fixtures import Response, bridge_configuration, intercept
from tests.test_signed_bridge_client import _client, _packet


def test_authenticated_assessment_has_preparation_and_receipt_records(tmp_path, monkeypatch):
    packet = _packet()
    packet.core_thesis = "private-example-payload"
    intercept(monkeypatch, lambda *args: Response(packet))
    client = _client(tmp_path)
    try:
        result = client.evaluate(packet)
        entries = client.ledger.entries()
        assert {"bridge_request_prepared", "bridge_signature_created",
                "bridge_response_authenticated", "bridge_assessment_received"}.issubset(
                    {entry["event"] for entry in entries})
        assert "private-example-payload" not in json.dumps(entries)
        assert result.requires_human_approval is True
        assert client.ledger.verify_chain()[0] is True
    finally:
        client.close()


@pytest.mark.parametrize("change", ["status", "valid_wrong_trace", "unsigned", "duplicate"])
def test_response_rejection_is_recorded(tmp_path, monkeypatch, change):
    packet = _packet()
    response = Response(packet)
    if change == "status":
        response.status = 201
    elif change == "valid_wrong_trace":
        response.headers = build_http_headers(response._raw, method="POST",
            path="/api/opportunities/intake", identity="wealthmachine", schema_version="1.1",
            recipient="daleobanks", direction="response", status="200", trace_id="other-trace",
            idempotency_key=packet.id, request_digest=body_digest(json.dumps(packet_to_wire(packet)).encode()))
    elif change == "duplicate":
        class Duplicated(dict):
            def items(self):
                return list(super().items()) + [("X-Signature", "0" * 64)]
        response.headers = Duplicated(response.headers)
    else:
        response.headers = {}
    intercept(monkeypatch, lambda *args: response)
    client = _client(tmp_path)
    try:
        with pytest.raises(BridgeSecurityError):
            client.evaluate(packet)
        assert client.ledger.replay("bridge_response_signature_rejected")
        assert client.ledger.replay("bridge_request_rejected")
        assert not client.ledger.replay("venture_assessment")
    finally:
        client.close()


def test_local_bridge_never_inherits_an_external_proxy(tmp_path, monkeypatch):
    import urllib.request
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        monkeypatch.setenv(name, "http://synthetic-proxy.invalid:3128")
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.setenv(name, "")
    original = urllib.request.build_opener
    seen = []
    def inspect_opener(*handlers):
        opener = original(*handlers)
        # A populated environment would install a ProxyHandler unless the
        # caller explicitly supplied an empty one. No network request occurs.
        assert any(isinstance(h, urllib.request.ProxyHandler) and h.proxies == {}
                   for h in handlers)
        assert not any(isinstance(h, urllib.request.ProxyHandler) for h in opener.handlers)
        seen.append(True)
        return opener
    monkeypatch.setattr(urllib.request, "build_opener", inspect_opener)
    packet = _packet()
    intercept(monkeypatch, lambda *args: Response(packet))
    client = _client(tmp_path)
    try:
        assert client.evaluate(packet).opportunity_packet_id == packet.id
        assert seen == [True]
    finally:
        client.close()
