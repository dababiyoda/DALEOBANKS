"""Failure drills: once a grant is spent, a provider failure is an
unconfirmed consequence — ledgered for reconciliation, reported as
failure, never as success or as an ordinary dry run, never retried."""

import pytest

from config import get_config, update_config
from db.session import init_db
from services.ledger import DecisionLedger, KillSwitch, RateGovernor, set_shared_instances, reset_shared_instances
from services.social_base import BaseSocialClient, SocialPostResult
from services.x_client import XClient
from tests.grant_helpers import grant_metadata, mint_publish_grant, mint_write_grant

TEXT = "Know your number. (Educational only — not financial advice.)"


class FailingPlatform(BaseSocialClient):
    platform = "x"

    def __init__(self, mode):
        super().__init__(enabled=True, live=True)
        self.mode, self.calls = mode, 0

    async def _publish_impl(self, *, content, kind="post", in_reply_to=None,
                            quote_to=None, intensity=1, metadata=None):
        self.calls += 1
        if self.mode == "raise":
            raise TimeoutError("platform did not answer")
        return SocialPostResult(platform="x", post_id="x:post/md_dry_1", dry_run=True, meta=metadata)


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    init_db()
    led = DecisionLedger(path=str(tmp_path / "ledger.jsonl"))
    set_shared_instances(ledger=led, kill_switch=KillSwitch(ledger=led),
                         governor=RateGovernor(max_actions=100, window_seconds=3600))
    config = get_config()
    for name in ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET", "X_BEARER_TOKEN"):
        monkeypatch.setattr(config, name, "")
    for name in ("ENABLE_LIKES", "ENABLE_DMS"):
        monkeypatch.setattr(config, name, True)
    previous = config.LIVE
    update_config(LIVE=True)
    yield led
    update_config(LIVE=previous)
    reset_shared_instances()


async def test_publish_that_raises_after_authority_is_ledgered_and_not_retried(ledger):
    client = FailingPlatform("raise")
    grant = mint_publish_grant("x", TEXT)
    with pytest.raises(TimeoutError):
        await client.publish(content=TEXT, metadata=grant_metadata(grant))
    # The single use is spent: a second attempt cannot double-post.
    replay = await client.publish(content=TEXT, metadata=grant_metadata(grant))
    assert replay.dry_run is True and client.calls == 1
    record = ledger.replay("publish_unconfirmed")[0]["payload"]
    assert record["capability_grant_id"] == grant.id
    assert record["reason"] == "provider_error: TimeoutError"
    assert TEXT not in str(ledger.entries())


async def test_publish_without_platform_receipt_is_unconfirmed_not_a_dry_run(ledger):
    client = FailingPlatform("no_receipt")
    grant = mint_publish_grant("x", TEXT)
    result = await client.publish(content=TEXT, metadata=grant_metadata(grant))
    assert result.dry_run is True and result.meta["unconfirmed"] is True
    assert ledger.replay("publish_unconfirmed")[0]["payload"]["reason"] == "no_platform_receipt"


async def test_live_off_dry_run_is_not_flagged_unconfirmed(ledger):
    update_config(LIVE=False)
    client = FailingPlatform("no_receipt")
    result = await client.publish(content=TEXT, metadata=grant_metadata(mint_publish_grant("x", TEXT)))
    assert result.dry_run is True and not (result.meta or {}).get("unconfirmed")
    assert ledger.replay("publish_unconfirmed") == []


class BrokenX:
    def like(self, tweet_id):
        raise ConnectionError("reset after send")


async def test_governed_write_failure_reports_false_and_is_ledgered(ledger):
    client = XClient()
    client.client = BrokenX()
    grant = mint_write_grant("like", "t-1")
    assert await client.like("t-1", capability_grant_id=grant.id) is False
    record = ledger.replay("write_unconfirmed")[0]["payload"]
    assert record == {**record, "family": "like", "resource": "t-1",
                      "capability_grant_id": grant.id,
                      "reason": "provider_error: ConnectionError"}


async def test_ungoverned_endpoint_failure_keeps_its_old_default(ledger, monkeypatch):
    monkeypatch.setattr(get_config(), "ENABLE_MEDIA", True)
    client = XClient()

    class BrokenUpload:
        def media_upload(self, **kwargs):
            raise ConnectionError("down")

    client.client = BrokenUpload()
    assert await client.upload_media("a.png") == "dry_run_media_id"
    assert ledger.replay("write_unconfirmed") == []
