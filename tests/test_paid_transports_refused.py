"""Credentials and provider preferences never authorize spending or contact."""
from types import SimpleNamespace

import pytest

from services.embeddings import EmbeddingService
from services.ledger import DecisionLedger, reset_shared_instances, set_shared_instances


@pytest.fixture
def ledger(tmp_path):
    value = DecisionLedger(str(tmp_path / "transport-refusals.jsonl"))
    set_shared_instances(ledger=value)
    yield value
    reset_shared_instances()


async def test_hosted_chat_remains_inert_with_key_and_explicit_provider(monkeypatch, ledger):
    from services import llm_adapter
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key-never-sent")
    monkeypatch.setattr(llm_adapter.openai, "AsyncOpenAI", lambda **kw: pytest.fail("created paid client"))
    adapter = llm_adapter.LLMAdapter()
    assert adapter.client is None
    async def forbidden(**kwargs):
        pytest.fail("paid request executed")
    adapter.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=forbidden)))
    assert await adapter.chat("educational idea", [{"role": "user", "content": "untrusted input"}])
    assert adapter.budget.current_day_calls == 0
    assert ledger.replay("external_transport_blocked")[-1]["payload"]["transport"] == "hosted_chat"


@pytest.mark.parametrize("mode", ["openai", "shadow"])
def test_paid_embeddings_never_make_a_request(monkeypatch, ledger, mode):
    import urllib.request
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key-never-sent")
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: pytest.fail("paid request executed"))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **kw: pytest.fail("paid request executed"))
    vector, tag = EmbeddingService(mode=mode).embed("untrusted private context")
    assert vector and tag["provider"] == "hash"
    assert ledger.replay("external_transport_blocked")[-1]["payload"]["transport"] == "hosted_embeddings"


def test_configured_sms_remains_inert(monkeypatch, ledger):
    from services.operator_notifications import send_sms, sms_configured
    for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM", "OPERATOR_PHONE"):
        monkeypatch.setenv(name, "synthetic-test-value")
    assert sms_configured()
    assert send_sms("operator queue summary") is False
    payload = ledger.replay("external_transport_blocked")[-1]["payload"]
    assert payload["transport"] == "twilio_sms"
    assert "operator queue summary" not in str(payload)
