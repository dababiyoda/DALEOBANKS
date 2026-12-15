"""EXPERIMENT-001 rehearsal: the frozen probe text, under a granted publish,
against a simulated X provider that answers in every way reality can.

The machine must tell the outcomes apart in its ledger — succeeded, refused,
unknown — and respond safely to each: one success creates one receipt, any
failure disarms and spends the grant, nothing is ever retried, and a
duplicate delivery cannot post twice. This proves readiness to meet reality;
it is not evidence about the audience (no ValidationResult is produced).
"""
from pathlib import Path
from types import SimpleNamespace

import pytest
import tweepy

from services.ledger import get_kill_switch
from tests.grant_helpers import mint_publish_grant
from tests.test_lastmile_authority import boundary  # noqa: F401 — shared fixture

PROBE = (Path(__file__).resolve().parents[1]
         / "docs/experiments/localized-education-probe-20261129/post.txt").read_text().strip()


def _http_error(cls, status):
    response = SimpleNamespace(status_code=status, reason="simulated", json=lambda: {}, text="")
    return cls(response)


class SimulatedX:
    """Answers create_tweet the way the chosen mode says."""

    def __init__(self, mode):
        self.mode, self.calls = mode, 0

    def create_tweet(self, **payload):
        self.calls += 1
        mode = self.mode
        if mode == "success":
            return SimpleNamespace(data={"id": "1870000000000000001"})
        if mode == "refused_duplicate":
            raise _http_error(tweepy.Forbidden, 403)
        if mode == "rate_limited":
            raise _http_error(tweepy.TooManyRequests, 429)
        if mode == "server_error":
            raise _http_error(tweepy.TwitterServerError, 503)
        if mode == "timeout":
            raise TimeoutError("read timed out after the request was sent")
        if mode == "connection_reset":
            raise ConnectionResetError("reset after send: completion unknown")
        if mode == "malformed_ack":
            return SimpleNamespace(data={})
        raise AssertionError(mode)


async def _publish(client, grant):
    return await client.create_tweet(PROBE, kind="post", draft_id="draft-1",
                                     capability_grant_id=grant.id,
                                     account_lane_id="test-lane", trace_id="test-trace")


def _outcomes(ledger):
    return [e["payload"] for e in ledger.replay("external_execution_result")]


EXPECTED = {
    "success": ("succeeded", ""),
    "refused_duplicate": ("refused", "provider_http_403"),
    "rate_limited": ("refused", "provider_http_429"),
    "server_error": ("unknown", "TwitterServerError"),
    "timeout": ("unknown", "TimeoutError"),
    "connection_reset": ("unknown", "ConnectionResetError"),
    "malformed_ack": ("unknown", "KeyError"),
}


@pytest.mark.parametrize("mode", sorted(EXPECTED))
async def test_every_provider_answer_is_classified_and_handled(boundary, mode):  # noqa: F811
    client, ledger, _ = boundary
    client._transport = SimulatedX(mode)
    grant = mint_publish_grant("x", PROBE)
    assert get_kill_switch().armed is True  # synthetic armed state from the fixture

    first = await _publish(client, grant)
    second = await _publish(client, grant)  # duplicate delivery of the same act

    outcome, reason = EXPECTED[mode]
    recorded = _outcomes(ledger)
    assert recorded[0]["outcome"] == outcome and recorded[0]["reason"] == reason
    # The duplicate delivery is either refused before any receipt or recorded
    # as definitely not executed — never a second success or unknown.
    assert [r["outcome"] for r in recorded[1:]] in ([], ["definitely_not_executed"])
    assert client._transport.calls == 1  # never retried, never posted twice
    if outcome == "succeeded":
        assert first == "1870000000000000001"
        assert recorded[0]["result_ref"] == "1870000000000000001"
        assert get_kill_switch().armed is True
    else:
        assert first in (None, "", False, "dry_run_tweet_id")
        assert get_kill_switch().armed is False  # any failure disarms the organ
    assert second in (None, "", False, "dry_run_tweet_id")
    assert PROBE not in str(ledger.entries())  # text by fingerprint only


def test_probe_text_is_the_frozen_artifact():
    assert "no asesoría financiera" in PROBE and "Sin datos personales" in PROBE
