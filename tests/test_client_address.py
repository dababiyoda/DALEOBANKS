"""The allowlist and rate limit act on an address the caller cannot choose."""
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from config import get_config
from services import security

ALLOWED = "203.0.113.7"
ATTACKER = "198.51.100.9"


@pytest.fixture
def call(monkeypatch):
    config = get_config()
    monkeypatch.setattr(config, "ALLOWED_IPS", [ALLOWED])
    app = FastAPI()

    @app.get("/who")
    def who(context: security.RequestContext = Depends(security.get_request_context)):
        return {"client_ip": context.client_ip}

    def run(hops, peer, *forwarded):
        monkeypatch.setattr(config, "TRUST_PROXY_HOPS", hops)
        client = TestClient(app, client=(peer, 40000))
        return client.get("/who", headers=[("X-Forwarded-For", value) for value in forwarded])
    return run


def test_a_caller_cannot_write_its_way_onto_the_allowlist(call):
    assert call(0, ATTACKER).status_code == 403
    assert call(0, ATTACKER, ALLOWED).status_code == 403


def test_an_allowed_caller_is_admitted_directly_and_behind_a_proxy(call):
    assert call(0, ALLOWED).status_code == 200
    assert call(1, "127.0.0.1", ALLOWED).json() == {"client_ip": ALLOWED}


@pytest.mark.parametrize("forwarded", [
    (f"{ALLOWED}, {ATTACKER}",),            # the proxy added the real caller last
    (ALLOWED, ATTACKER),                    # the same, as two headers
    (f"{ALLOWED},",),                       # nothing usable where the proxy writes
])
def test_what_the_caller_wrote_before_the_proxy_is_ignored(call, forwarded):
    assert call(1, "127.0.0.1", *forwarded).status_code == 403


def test_two_proxies_read_the_second_entry_from_the_right(call):
    assert call(2, "127.0.0.1", f"{ATTACKER}, {ALLOWED}, 10.0.0.1").status_code == 200
    assert call(2, "127.0.0.1", f"{ALLOWED}, {ATTACKER}, 10.0.0.1").status_code == 403


def test_a_request_that_skipped_a_proxy_is_judged_by_its_own_address(call):
    assert call(2, ATTACKER, ALLOWED).status_code == 403


def test_one_caller_keeps_one_rate_limit_whatever_it_claims(call, monkeypatch):
    monkeypatch.setattr(get_config(), "ALLOWED_IPS", [])
    seen = {call(1, "127.0.0.1", f"10.9.8.{i}, {ATTACKER}").json()["client_ip"] for i in range(5)}
    assert seen == {ATTACKER}
