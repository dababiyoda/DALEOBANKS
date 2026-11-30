"""Read-only operational judgment. Liveness never implies authority."""

import os
from datetime import datetime, UTC
from typing import Any, Dict

from config import get_config
from services.ledger import get_ledger
from services.logging_utils import get_logger

logger = get_logger(__name__)


def read_runtime_safety(*, crisis: Any, clients: Dict[str, Any], heartbeat: Any) -> Dict[str, Any]:
    """Read every required state without resetting breakers or arming anything.

    A known unsafe condition dominates an unavailable reading. Otherwise any
    unknown yields None. An empty breaker map means no breaker has tripped;
    it does not assert platform readiness or permission to perform an act.
    """
    errors = []
    live = crisis_paused = ledger_ok = constitutional_violation = None
    crisis_reason = None
    broken_at = None
    breakers = None
    heartbeat_tripped = None
    try:
        live = get_config().LIVE
        if type(live) is not bool:
            raise ValueError("LIVE is not a boolean")
    except Exception:
        live = None
        errors.append("arming_state_unavailable")
        logger.exception("runtime safety: arming state unreadable")
    try:
        crisis_paused = crisis.is_paused()
        if type(crisis_paused) is not bool:
            raise ValueError("crisis pause is not a boolean")
        crisis_reason = crisis.reason
    except Exception:
        crisis_paused, crisis_reason = None, "unavailable"
        errors.append("crisis_state_unavailable")
        logger.exception("runtime safety: crisis state unreadable")
    try:
        ledger = get_ledger()
        if os.path.getsize(ledger.path) == 0 or not ledger.entries():
            raise OSError("ledger has no durable history")
        ledger_ok, broken_at = ledger.verify_chain()
        if type(ledger_ok) is not bool:
            raise ValueError("ledger integrity is not a boolean")
        violations = ledger.replay("constitutional_violation")
        if not isinstance(violations, list):
            raise ValueError("constitutional state is not readable")
        constitutional_violation = bool(violations)
    except Exception:
        ledger_ok, broken_at, constitutional_violation = None, None, None
        errors.append("ledger_state_unavailable")
        logger.exception("runtime safety: ledger state unreadable")
    try:
        heartbeat_tripped = heartbeat.breaker_tripped
        if type(heartbeat_tripped) is not bool:
            raise ValueError("heartbeat breaker state is not a boolean")
        breakers = {}
        for platform, client in clients.items():
            states = {}
            for endpoint, breaker in client.circuit_breakers.items():
                # CircuitBreaker.is_open() resets counters after timeout.
                # The operator's read must never perform that mutation.
                tripped = breaker.failure_count >= breaker.failure_threshold
                elapsed = False
                if breaker.last_failure_time is not None:
                    now = datetime.now(breaker.last_failure_time.tzinfo)
                    elapsed = now - breaker.last_failure_time > breaker.reset_timeout
                states[endpoint] = "open" if tripped and not elapsed else "closed"
            breakers[platform] = states
    except Exception:
        breakers = None
        errors.append("breaker_state_unavailable")
        logger.exception("runtime safety: breaker state unreadable")
    open_breaker = breakers is not None and any(
        state == "open" for endpoints in breakers.values() for state in endpoints.values()
    )
    if (ledger_ok is False or crisis_paused is True or constitutional_violation is True
            or open_breaker or heartbeat_tripped is True):
        verdict = False
    elif errors:
        verdict = None
    else:
        verdict = True
    return {
        "ok": True, "timestamp": datetime.now(UTC).isoformat(),
        "safe_to_operate": verdict, "live": live,
        "crisis_paused": crisis_paused, "crisis_reason": crisis_reason,
        "ledger_ok": ledger_ok, "ledger_broken_at": broken_at,
        "constitutional_violation": constitutional_violation,
        "breakers": breakers, "heartbeat_breaker_tripped": heartbeat_tripped,
        "read_errors": errors,
    }
