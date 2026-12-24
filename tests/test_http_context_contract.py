"""Attack the HTTP envelope while preserving the authenticated transport core."""
import hashlib
import json
import re
import tomllib
from pathlib import Path

import pytest

from adapters.bridge_transport import BridgeSecurityError, NonceCache
from services import bridge_http as wire

KEY = "isolated-synthetic-signing-key-32-bytes-minimum"
BODY = b'{"id":"packet-fixture"}'
PATH = "/api/opportunities/intake"


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("WEALTHMACHINE_SIGNING_KEY", KEY)
    monkeypatch.delenv("BRIDGE_HTTP_MAX_SKEW_SECONDS", raising=False)


def headers():
    return wire.build_http_headers(BODY, method="POST", path=PATH,
        identity="daleobanks", schema_version="1.1", idempotency_key="packet-fixture",
        trace_id="trace-fixture")


def verify(value, body=BODY, method="POST", path=PATH, cache=None, **kwargs):
    return wire.verify_http_headers(value, body, method=method, path=path,
        nonce_cache=cache or NonceCache(), expected_sender="daleobanks",
        expected_recipient="wealthmachine", expected_operation="opportunity.evaluate", **kwargs)


def test_exact_http_context_verifies_without_authority(configured):
    result = verify(headers())
    assert result["trace_id"] == "trace-fixture"
    assert result["identity_isolated"] == "false"
    assert not {"grant", "authorized", "execution_authority", "approved"} & result.keys()


@pytest.mark.parametrize("change", ["method", "path", "body", "trace", "protocol",
    "signature_version", "missing_context", "body_hash", "unicode_signature",
    "blank_idempotency", "spaced_idempotency", "newline_nonce", "duplicate_signature"])
def test_changed_context_is_refused_before_nonce_consumption(configured, change):
    valid = headers()
    altered = dict(valid)
    body, method, path = BODY, "POST", PATH
    if change == "method":
        method = "GET"
    elif change == "path":
        path = "/api/ventures/evaluate"
    elif change == "body":
        body += b" "
    elif change == "trace":
        altered[wire.core.H_TRACE] = "different-trace"
    elif change == "protocol":
        altered[wire.H_PROTOCOL] = "old"
    elif change == "signature_version":
        altered[wire.H_SIGNATURE_VERSION] = "hmac-sha1/1"
    elif change == "missing_context":
        del altered[wire.H_SIGNATURE]
    elif change == "body_hash":
        altered[wire.H_BODY] = "f" * 64
    elif change == "unicode_signature":
        altered[wire.H_SIGNATURE] = "é" * 64
    elif change == "blank_idempotency":
        altered[wire.core.H_IDEMPOTENCY] = ""
    elif change == "spaced_idempotency":
        altered[wire.core.H_IDEMPOTENCY] = "a b"
    elif change == "newline_nonce":
        altered[wire.core.H_NONCE] = "a\nb"
    else:
        altered[wire.core.H_SIGNATURE.lower()] = altered[wire.core.H_SIGNATURE]
    cache = NonceCache()
    with pytest.raises(BridgeSecurityError):
        verify(altered, body, method, path, cache)
    assert verify(valid, cache=cache)["signed"] == "true"


def test_valid_signature_cannot_substitute_another_trace(configured):
    with pytest.raises(BridgeSecurityError, match="trace"):
        verify(headers(), expected_trace="another-approved-trace")


@pytest.mark.parametrize("key", ["", "short-shared-secret"])
def test_missing_or_weak_key_is_refused(configured, monkeypatch, key):
    monkeypatch.setenv("WEALTHMACHINE_SIGNING_KEY", key)
    with pytest.raises(BridgeSecurityError, match="signing configuration"):
        headers()


@pytest.mark.parametrize("seconds", ["0", "301", "unknown"])
def test_invalid_clock_window_is_not_permission(configured, monkeypatch, seconds):
    value = headers()
    monkeypatch.setenv("BRIDGE_HTTP_MAX_SKEW_SECONDS", seconds)
    with pytest.raises(BridgeSecurityError, match="window"):
        verify(value)


def test_clock_skew_can_be_narrowed(configured, monkeypatch):
    value = headers()
    timestamp = int(value[wire.core.H_TIMESTAMP])
    monkeypatch.setenv("BRIDGE_HTTP_MAX_SKEW_SECONDS", "10")
    monkeypatch.setattr(wire.time, "time", lambda: timestamp + 11)
    with pytest.raises(BridgeSecurityError, match="window"):
        verify(value)


def kernel_requirements(root: Path) -> dict[str, list[str]]:
    """Every active requirement on the Kernel boundary package, per file that installs it. Comments do not count."""
    lines = [line.split(" #")[0].strip() for line in (root / "requirements.txt").read_text().splitlines()]
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    declared = [*project.get("dependencies", []),
                *(dep for group in project.get("optional-dependencies", {}).values() for dep in group)]
    found = {"requirements.txt": lines, "pyproject.toml": declared}
    found = {source: [dep for dep in deps if re.match(r"uniimente[-_.]kernel[-_.]boundaries\b", dep, re.I)]
             for source, deps in found.items()}
    return found


def test_local_contract_bytes_are_pinned():
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "contracts/bridge-http-v1.json").read_text())
    assert hashlib.sha256(Path(wire.__file__).read_bytes()).hexdigest() == manifest["implementation_sha256"]
    assert wire.PROTOCOL_VERSION == manifest["http_protocol"]
    assert wire.SIGNATURE_VERSION == manifest["signature_version"]
    expected = ("uniimente-kernel-boundaries @ https://github.com/dababiyoda/uniimente-kernel/archive/"
                f"{manifest['kernel_boundary_pin']}.tar.gz")
    for source, found in kernel_requirements(root).items():
        assert found == [expected], source


def test_canonical_logical_digest_changes_only_with_intent():
    args = {"method": "POST", "path": PATH, "trace_id": "trace-fixture"}
    baseline = wire.logical_request_digest(BODY, **args)
    assert baseline == wire.logical_request_digest(BODY, **args)
    for replacement in ({"method": "GET"}, {"path": "/api/ventures/evaluate"},
                        {"trace_id": "different"}):
        assert wire.logical_request_digest(BODY, **{**args, **replacement}) != baseline
    assert wire.logical_request_digest(BODY + b" ", **args) != baseline
