"""Read the operator's pilot log and say what is done, what is late, and what the pilot measured.

    python -m scripts.pilot_report LOG.jsonl
    python -m scripts.pilot_report LOG.jsonl --packet OPPORTUNITY_ID --reviewed-by OPERATOR_SUBJECT

The log is one JSON object a line, kept outside the repository; docs/pilot/PILOT-001/README.md lists the events.
The script reads one file and prints. It contacts nobody, records nothing and grants nothing. With --packet, once the
window has closed, it prints the body for ``POST /api/validation-results``; a person reviews the receipts and submits
it. Without --reviewed-by that body stays unattested and cannot count as external evidence.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

# Proposed before launch in docs/pilot/PILOT-001/README.md. Change them there and here before the offer is live, never after.
WINDOW = timedelta(days=14)
DELIVER_WITHIN = timedelta(hours=24)
ANSWER_WITHIN = timedelta(hours=24)
CHECK_RECEIPT_AFTER = timedelta(hours=72)
TARGET_BUYERS = 3
MIN_VISITS = 100

ORDER_EVENTS = ("paid", "settled", "delivered", "confirmed", "refund_requested", "refunded")
EVENTS = ORDER_EVENTS + ("offer_live", "offer_down", "visits", "question", "answered", "complaint", "platform_warning")
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{2,127}")
_PERSONAL = re.compile(r"@|\+?\d[\d ()-]{8,}\d")


class LogError(ValueError):
    """The log cannot be trusted as written; fix the line, never the measurement."""


def _when(value) -> datetime:
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise LogError(f"not a timestamp: {value!r}") from None
    if at.utcoffset() is None:
        raise LogError(f"timestamp needs a timezone: {value!r}")
    return at


def _cents(value) -> int:
    try:
        amount = Decimal(str(value))
        cents = amount * 100
        if isinstance(value, bool) or not amount.is_finite() or cents != cents.to_integral_value() or cents <= 0:
            raise InvalidOperation
    except InvalidOperation:
        raise LogError(f"not a positive amount of money: {value!r}") from None
    return int(cents)


def parse(lines) -> list[dict]:
    events = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            if not isinstance(event, dict) or event.get("event") not in EVENTS:
                raise LogError(f"unknown event; use one of {', '.join(EVENTS)}")
            event["at"] = _when(event.get("at"))
            # A processor id can be all digits, so `ref` is held to its own shape and not to the phone-number check.
            if any(isinstance(v, str) and _PERSONAL.search(v) for k, v in event.items() if k != "ref"):
                raise LogError("looks like an email address or phone number; log an order label, never a person")
            if event["event"] != "visits" and not (isinstance(event.get("ref"), str) and REF.fullmatch(event["ref"])):
                raise LogError("needs `ref`: the receipt, message or page this line rests on")
            if event["event"] in ORDER_EVENTS + ("question", "answered") and not event.get("order"):
                raise LogError("needs `order`")
            if event["event"] == "visits" and (type(event.get("count")) is not int or event["count"] < 0):
                raise LogError("needs a whole `count`")
            if event["event"] == "complaint" and type(event.get("misleading")) is not bool:
                raise LogError("needs `misleading`: true or false")
            if event["event"] == "paid":
                event["cents"] = _cents(event.get("amount"))
                if not re.fullmatch(r"[A-Z]{3}", str(event.get("currency"))):
                    raise LogError("needs `currency`, such as USD")
                if event.get("buyer") not in ("unrelated", "known"):
                    raise LogError("needs `buyer`: unrelated, or known to the operator")
        except (json.JSONDecodeError, LogError) as exc:
            raise LogError(f"line {number}: {exc}") from None
        events.append(event)
    return sorted(events, key=lambda e: e["at"])


def measure(events: list[dict], now: datetime) -> dict:
    live = [e for e in events if e["event"] == "offer_live"]
    if len(live) != 1:
        raise LogError("the log needs exactly one offer_live line")
    start, planned_end = live[0]["at"], live[0]["at"] + WINDOW
    if events[0]["at"] < start:
        raise LogError("an event is dated before the offer was live")
    if events[-1]["at"] > now:
        raise LogError("an event is dated in the future")

    orders: dict[str, dict] = {}
    for e in events:
        if e["event"] not in ORDER_EVENTS:
            continue
        order = orders.setdefault(e["order"], {})
        if e["event"] in order:
            raise LogError(f"order {e['order']} has two {e['event']} lines")
        if e["event"] != "paid" and "paid" not in order:
            raise LogError(f"order {e['order']} is {e['event']} before it is paid")
        if e["event"] == "confirmed" and "delivered" not in order:
            raise LogError(f"order {e['order']} is confirmed before it is delivered")
        order[e["event"]] = e
    receipts = [o["paid"]["ref"] for o in orders.values()]
    if len(receipts) != len(set(receipts)):
        raise LogError("two orders rest on the same payment receipt")
    if len({o["paid"]["currency"] for o in orders.values()}) > 1:
        raise LogError("the pilot takes one currency")

    stops = [e for e in events if e["event"] == "platform_warning" or (e["event"] == "complaint" and e["misleading"])]
    down = next((e["at"] for e in events if e["event"] == "offer_down"), None)
    end = min([planned_end] + ([down] if down else []))
    # Only orders placed while the offer was open count; later steps on those orders still do.
    inside = {k: o for k, o in orders.items() if o["paid"]["at"] <= end}
    strangers = {k: o for k, o in inside.items() if o["paid"]["buyer"] == "unrelated"}
    kept = {k: o for k, o in strangers.items() if "refunded" not in o and "refund_requested" not in o}
    settled = {k: o for k, o in kept.items() if "settled" in o}
    complete = {k: o for k, o in settled.items() if "confirmed" in o}

    todo = []
    for k, o in orders.items():
        if "refunded" in o:
            continue
        if "refund_requested" in o:
            todo.append((o["refund_requested"]["at"] + ANSWER_WITHIN, f"refund order {k}"))
            continue
        if "delivered" not in o:
            todo.append((o["paid"]["at"] + DELIVER_WITHIN, f"deliver order {k}"))
        elif "confirmed" not in o:
            todo.append((o["delivered"]["at"] + CHECK_RECEIPT_AFTER, f"ask order {k} whether the kit arrived"))
    asked: dict[str, list] = {}
    for e in events:
        if e["event"] == "question":
            asked.setdefault(e["order"], []).append(e["at"])
        elif e["event"] == "answered":
            if not asked.get(e["order"]):
                raise LogError(f"order {e['order']} has an answer without a question")
            asked[e["order"]].pop(0)
    todo += [(at + ANSWER_WITHIN, f"answer order {k}") for k, waiting in asked.items() for at in waiting]
    if down is None and (stops or now >= planned_end):
        todo.append((stops[0]["at"] if stops else planned_end, "take the offer down"))

    visits = max((e["count"] for e in events if e["event"] == "visits" and e["at"] <= end + timedelta(days=1)), default=None)
    if stops:
        verdict, why = "failure", "a stop condition fired: " + ", ".join(e["event"] for e in stops)
    elif len(complete) >= TARGET_BUYERS:
        verdict, why = "success", f"{len(complete)} unrelated buyers paid, received the kit and kept it"
    elif strangers:
        verdict, why = "mixed", f"{len(strangers)} unrelated buyer(s) paid; {len(complete)} of {TARGET_BUYERS} completed"
    elif visits is not None and visits >= MIN_VISITS:
        verdict, why = "negative", f"{visits} visits and no unrelated buyer"
    else:
        verdict, why = "inconclusive", f"no unrelated buyer, and too few visits to judge the offer ({visits} of {MIN_VISITS})"
    unsettled = sorted(k for k in kept if k not in settled)
    return {
        "window": {"start": start.isoformat(), "end": end.isoformat(), "closed": now >= end},
        "visits": visits, "orders_paid": len(inside), "unrelated_buyers": len(strangers),
        "known_buyers_not_counted": len(inside) - len(strangers), "orders_after_close": len(orders) - len(inside),
        "delivered": sum("delivered" in o for o in inside.values()),
        "delivered_on_time": sum("delivered" in o and o["delivered"]["at"] - o["paid"]["at"] <= DELIVER_WITHIN
                                 for o in inside.values()),
        "confirmed": sum("confirmed" in o for o in inside.values()),
        "refunded": sum("refunded" in o for o in inside.values()),
        "completed_unrelated": len(complete), "settled_unrelated": len(settled),
        "settled_cents": sum(o["paid"]["cents"] for o in settled.values()),
        "currency": next((o["paid"]["currency"] for o in orders.values()), None),
        "awaiting_settlement": unsettled,
        "verdict": verdict, "why": why,
        "next": [{"task": t, "due": due.isoformat(), "late": now > due} for due, t in sorted(todo)],
        "receipt_refs": sorted(o["paid"]["ref"] for o in settled.values()),
        "evidence_refs": sorted({e["ref"] for e in events if e.get("ref")}),
    }


def result_body(m: dict, *, packet: str, reviewed_by: str | None) -> dict:
    """The body for POST /api/validation-results. Only a named reviewer's version claims to be reviewed evidence."""
    if not m["window"]["closed"]:
        raise LogError("the window is still open")
    if m["awaiting_settlement"]:
        raise LogError(f"payments not settled yet: {', '.join(m['awaiting_settlement'])}")
    outcomes = {k: m[k] for k in ("visits", "orders_paid", "unrelated_buyers", "known_buyers_not_counted", "delivered",
                                  "delivered_on_time", "confirmed", "refunded", "completed_unrelated")}
    reviewed = reviewed_by is not None
    metadata = {"mode": "observed", "evidence_origin": "external", "external": True, "evidence_verified": reviewed}
    if m["settled_unrelated"]:
        amount = m["settled_cents"] / 100
        outcomes |= {"revenue_amount": amount, "paid_count": m["settled_unrelated"], "currency": m["currency"]}
        if reviewed:
            metadata["payment_verification"] = {
                "status": "settled", "method": "operator_transaction_review", "verified_by": reviewed_by,
                "amount": amount, "count": m["settled_unrelated"], "currency": m["currency"],
                "receipt_refs": m["receipt_refs"]}
    return {
        "attest_external_evidence": reviewed, "opportunity_packet_id": packet, "experiment_ref": "PILOT-001",
        "validation_type": "paid_pilot",
        "hypothesis": "Unrelated savers will pay for the starter kit, receive it and keep it",
        "intervention": "One offer page, one price, manual delivery (docs/pilot/PILOT-001)",
        "observation_window_start": m["window"]["start"], "observation_window_end": m["window"]["end"],
        "success_threshold": f">={TARGET_BUYERS} unrelated buyers paid, settled, confirmed receipt and kept the kit",
        "failure_threshold": f"0 unrelated buyers with >={MIN_VISITS} visits, or any stop condition",
        "measured_outcomes": outcomes, "raw_evidence_refs": m["evidence_refs"],
        "evidence_tier": "payment" if m["settled_unrelated"] else "observation", "evidence_quality": 0.7,
        "result_classification": m["verdict"], "causal_note": m["why"], "metadata": metadata,
        "next_decision": "Founder decides whether to continue, change the offer or stop",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("log")
    parser.add_argument("--packet", help="opportunity packet id; prints the evidence body once the window has closed")
    parser.add_argument("--reviewed-by", help="the authenticated operator who checked every receipt")
    args = parser.parse_args(argv)
    try:
        with open(args.log, encoding="utf-8") as handle:
            measured = measure(parse(handle), datetime.now(UTC))
        out = result_body(measured, packet=args.packet, reviewed_by=args.reviewed_by) if args.packet else measured
    except (OSError, LogError) as exc:
        print(f"pilot log refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
