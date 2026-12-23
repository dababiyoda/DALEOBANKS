"""Durable one-delivery admission for signed human SMS commands.

A claimed message is never retried automatically, including after a crash.
Recovery requires a new signed message naming the exact pending request.
"""
from __future__ import annotations

import re

from services.authority_state import authority_transaction
from services.execution_scope import payload_hash


def claim_signed_message(ledger, params: dict) -> None:
    message_id = params.get("MessageSid", "")
    if not re.fullmatch(r"SM[0-9a-fA-F]{32}", message_id):
        ledger.record("operator_sms_rejected", {"reason": "missing_or_invalid_message_id"})
        raise ValueError("A valid signed message ID is required")
    digest = payload_hash(params)
    with authority_transaction(ledger.path) as db:
        if ledger.verify_chain()[0] is not True:
            raise RuntimeError("Operator ledger integrity unavailable")
        if any(e["payload"].get("message_id") == message_id
               for e in ledger.replay("operator_sms_accepted")):
            ledger.record("operator_sms_rejected", {"reason": "message_replay", "message_id": message_id})
            raise ValueError("This signed message was already received")
        db.execute("CREATE TABLE IF NOT EXISTS operator_messages (id TEXT PRIMARY KEY, digest TEXT NOT NULL)")
        if db.execute("SELECT id FROM operator_messages WHERE id=?", (message_id,)).fetchone():
            ledger.record("operator_sms_rejected", {"reason": "message_replay", "message_id": message_id})
            raise ValueError("This signed message was already received")
        ledger.record("operator_sms_accepted", {"message_id": message_id, "payload_sha256": digest})
        db.execute("INSERT INTO operator_messages(id,digest) VALUES(?,?)", (message_id, digest))
