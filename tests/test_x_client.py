"""Unit tests for the X client wrapper covering DM and media helpers."""

from __future__ import annotations

import sys
import types
from unittest.mock import MagicMock

import pytest

# Provide a minimal tweepy stub so the client module can be imported without the
# real dependency present in the test environment.
class _TooManyRequests(Exception):
    pass


class _Paginator:
    def __init__(self, *args, **kwargs):  # pragma: no cover - simple stub
        self.args = args
        self.kwargs = kwargs

    def flatten(self, limit=None):  # pragma: no cover - simple stub
        return []


sys.modules.setdefault(
    "tweepy",
    types.SimpleNamespace(
        Client=MagicMock,
        TooManyRequests=_TooManyRequests,
        Paginator=_Paginator,
    ),
)

from services.x_client import XClient


@pytest.fixture(autouse=True)
def isolated_client_configuration(monkeypatch):
    """These unit cases replace the client explicitly; initialization needs no service.

    Other tests edit the shared Config object. Restore all mutations here and
    ensure synthetic settings cannot accidentally trigger Tweepy's get_me call.
    OS-level network isolation is supplied independently by offline_test.py.
    """
    from config import get_config
    config = get_config()
    for name in ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET", "X_BEARER_TOKEN"):
        monkeypatch.setattr(config, name, "")
    for name in ("LIVE", "ENABLE_DMS", "ENABLE_MEDIA"):
        monkeypatch.setattr(config, name, getattr(config, name))


def _bind_async(method, instance):
    return types.MethodType(method, instance)


@pytest.mark.asyncio
async def test_send_dm_respects_live_toggle(monkeypatch: pytest.MonkeyPatch) -> None:
    client = XClient()

    captured = {}

    async def fake_execute(
        self,
        *,
        endpoint,
        enabled,
        default_result,
        func,
        require_live=True,
        **kwargs,
    ):
        captured.update(
            {
                "endpoint": endpoint,
                "enabled": enabled,
                "require_live": require_live,
            }
        )
        return default_result

    monkeypatch.setattr(client, "_execute_write", _bind_async(fake_execute, client))

    result = await client.send_dm("42", "hello")

    assert result is False
    assert captured["endpoint"] == "send_dm"
    assert captured["enabled"] is True
    # Default config has LIVE disabled, so the call should be a dry run.
    assert captured["require_live"] is True


@pytest.mark.asyncio
async def test_send_dm_executes_when_live(monkeypatch: pytest.MonkeyPatch) -> None:
    client = XClient()
    client.config.LIVE = True
    client.config.ENABLE_DMS = True

    class DummyClient:
        def __init__(self):
            self.calls = []

        def send_direct_message(self, recipient_id: str, text: str):
            self.calls.append((recipient_id, text))
            return {"dm_event_id": "remote-dm-1"}

    dummy = DummyClient()
    client._transport = dummy

    async def fake_execute(
        self,
        *,
        endpoint,
        enabled,
        default_result,
        func,
        require_live=True,
        **kwargs,
    ):
        assert endpoint == "send_dm"
        assert enabled is True
        assert require_live is True
        return func()

    monkeypatch.setattr(client, "_execute_write", _bind_async(fake_execute, client))

    result = await client.send_dm("123", "Value-first note")

    assert result is True
    assert dummy.calls == [("123", "Value-first note")]


@pytest.mark.asyncio
async def test_upload_media_supports_video(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    client = XClient()
    client.config.LIVE = True
    client.config.ENABLE_MEDIA = True

    media_file = tmp_path / "clip.mp4"
    media_file.write_bytes(b"fake")

    class DummyClient:
        def __init__(self):
            self.categories = []

        def media_upload(self, filename: str, media_category: str, file=None):
            self.categories.append((filename, media_category))
            response = MagicMock()
            response.media_id_string = "9876543210"
            return response

    dummy = DummyClient()
    client._transport = dummy

    async def fake_execute(
        self,
        *,
        endpoint,
        enabled,
        default_result,
        func,
        require_live=True,
        **kwargs,
    ):
        assert endpoint == "upload_media"
        assert enabled is True
        assert require_live is True
        return func()

    monkeypatch.setattr(client, "_execute_write", _bind_async(fake_execute, client))

    media_id = await client.upload_media(str(media_file), media_type="video")

    assert media_id == "9876543210"
    # Ensure the X API receives the correct media category for video uploads.
    assert dummy.categories[-1][1] == "tweet_video"
