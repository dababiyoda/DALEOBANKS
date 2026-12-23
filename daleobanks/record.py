"""Record what happened in the world, by name, from the command line.

Each event maps to one guarded service method; this adds no rule of its own
and removes none. Nothing here contacts anyone, charges anyone, or publishes.

    python -m daleobanks record                       # events and their fields
    python -m daleobanks record sale --data '{...}'   # or --data @file.json
"""

from __future__ import annotations

import inspect
import json
from dataclasses import asdict
from typing import Any, Callable, Dict

from services.community import CommunityOperatingSystem
from services.corrections import CorrectionLedger
from services.participant_ladder import ParticipantLadder


def _events() -> Dict[str, Callable[..., Any]]:
    ladder, fix, com = ParticipantLadder(), CorrectionLedger(), CommunityOperatingSystem()
    return {
        "participant": ladder.register,
        "consent": ladder.record_consent,
        "advancement": ladder.record_advancement,
        "rung": ladder.advance_rung,
        "owned-relationship": ladder.record_owned_relationship,
        "sale": ladder.record_commerce,
        "refund": ladder.record_refund,
        "collaboration": ladder.record_collaboration,
        "handoff": ladder.prepare_handoff,
        "handoff-outcome": ladder.record_handoff_outcome,
        "correction": fix.issue,
        "correction-published": fix.record_published,
        "correction-acknowledged": fix.record_acknowledged,
        "cohort": com.create_cohort,
        "cohort-join": com.join,
        "cohort-step": com.complete_step,
    }


def _fields(method: Callable[..., Any]) -> Dict[str, inspect.Parameter]:
    return {n: p for n, p in inspect.signature(method).parameters.items()
            if n != "session"}


def describe() -> Dict[str, Any]:
    return {
        name: {n: f"{p.annotation}" + (" (required)" if p.default is p.empty else "")
               for n, p in _fields(method).items()}
        for name, method in _events().items()
    }


def _check_type(name: str, value: Any, annotation: str) -> None:
    # "false" is a truthy string. On `voluntary` or `delivered` that would
    # invent consent or a delivery, so types are checked, never coerced.
    ok = {
        "bool": isinstance(value, bool),
        "float": isinstance(value, (int, float)) and not isinstance(value, bool),
        "str": isinstance(value, str),
    }.get(annotation, isinstance(value, list) and all(isinstance(v, str) for v in value))
    if not ok:
        raise ValueError(f"{name} must be {annotation}, got {value!r}")


def _no_constant(token: str) -> Any:
    raise ValueError(f"{token} is not a number")


def record_event(session: Any, event: str, data: str) -> Dict[str, Any]:
    events = _events()
    if event not in events:
        raise ValueError(f"unknown event {event!r}; one of {sorted(events)}")
    if data.startswith("@"):
        with open(data[1:], encoding="utf-8") as handle:
            data = handle.read()
    payload = json.loads(data or "{}", parse_constant=_no_constant)
    if not isinstance(payload, dict):
        raise ValueError("--data must be a JSON object")
    fields = _fields(events[event])
    unknown = sorted(set(payload) - set(fields))
    missing = sorted(n for n, p in fields.items()
                     if p.default is p.empty and n not in payload)
    if unknown or missing:
        raise ValueError(f"missing fields {missing}; unknown fields {unknown}")
    for name, value in payload.items():
        _check_type(name, value, str(fields[name].annotation))
    return asdict(events[event](session, **payload))
