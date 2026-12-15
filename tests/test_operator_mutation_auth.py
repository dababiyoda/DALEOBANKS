"""Legacy steering routes are operator surfaces, not public commands."""
from datetime import datetime, timedelta, UTC

import httpx
import jwt
import pytest

from config import get_config


@pytest.mark.parametrize("path,body", [
    ("/api/mode", {"mode": "FAME"}),
    ("/api/propose", {}),
    ("/api/note", {"text": "untrusted steering"}),
    ("/api/redirect", {"label": "untrusted", "target_url": "https://example.com"}),
    ("/api/policy/work-check", {"category": "security_repair", "requested_work": "untrusted"}),
])
@pytest.mark.parametrize("role", [None, "service", "viewer"])
async def test_unauthorized_caller_cannot_change_operator_state(path, body, role):
    from app import app
    config = get_config()
    headers = {}
    if role:
        claims = {"sub": "synthetic-unprivileged", "roles": [role],
                  "exp": datetime.now(UTC) + timedelta(minutes=1)}
        if config.JWT_ISSUER:
            claims["iss"] = config.JWT_ISSUER
        if config.JWT_AUDIENCE:
            claims["aud"] = config.JWT_AUDIENCE
        headers["Authorization"] = "Bearer " + jwt.encode(claims, config.JWT_SECRET, algorithm="HS256")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(path, json=body, headers=headers)
    assert response.status_code == 403


async def test_pending_payloads_are_private_operator_data():
    from app import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/operator/requests")
    assert response.status_code == 403
