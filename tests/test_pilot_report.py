"""The pilot log measures honestly and ends in the existing evidence intake. Every order here is invented."""
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from scripts import pilot_report as pr

START = datetime(2026, 1, 1, 12, tzinfo=UTC)
AFTER = START + timedelta(days=30)
PILOT = Path(__file__).resolve().parents[1] / "docs" / "pilot" / "PILOT-001"


def line(hours, event, **fields):
    row = {"at": (START + timedelta(hours=hours)).isoformat(), "event": event, **fields}
    if event != "visits":
        row.setdefault("ref", f"{event}-{fields.get('order', 'x')}")
    return row


def sale(n, *, hours=24, buyer="unrelated", steps=("delivered", "confirmed", "settled"), **extra):
    order = f"order-{n:03d}"
    paid = line(hours, "paid", order=order, amount="19.00", currency="USD", buyer=buyer, **extra)
    return [paid] + [line(hours + i, step, order=order) for i, step in enumerate(steps, 1)]


def measure(*rows, now=AFTER):
    rows = [line(0, "offer_live")] + [r for row in rows for r in (row if isinstance(row, list) else [row])]
    return pr.measure(pr.parse(json.dumps(r) for r in rows), now)


@pytest.mark.parametrize("rows, verdict", [
    ([sale(1), sale(2), sale(3)], "success"),
    ([sale(1), sale(2)], "mixed"),
    ([sale(1), sale(2), sale(3, steps=("delivered", "settled"))], "mixed"),               # never confirmed
    ([sale(1), sale(2), sale(3, steps=("delivered", "confirmed"))], "mixed"),             # never settled
    ([sale(1), sale(2), sale(3, steps=("delivered", "confirmed", "settled", "refunded"))], "mixed"),
    ([sale(1), sale(2), sale(3, buyer="known")], "mixed"),
    ([sale(1), sale(2), sale(3, hours=24 * 15)], "mixed"),                                # after closing
    ([sale(1, buyer="known"), line(48, "visits", count=20)], "inconclusive"),
    ([line(48, "visits", count=100)], "negative"),
    ([line(48, "visits", count=99)], "inconclusive"),
    ([], "inconclusive"),
    ([sale(1), sale(2), sale(3), line(90, "complaint", misleading=True)], "failure"),
    ([sale(1), sale(2), sale(3), line(90, "platform_warning")], "failure"),
    ([sale(1), sale(2), sale(3), line(90, "complaint", misleading=False)], "success"),
])
def test_the_verdict_follows_the_rule_written_before_launch(rows, verdict):
    assert measure(*rows)["verdict"] == verdict


def test_it_says_what_is_due_and_what_is_late():
    now = START + timedelta(hours=60)
    m = measure(sale(1, steps=()), sale(2, hours=50, steps=()), line(20, "question", order="order-009"), now=now)
    assert [(t["task"], t["late"]) for t in m["next"]] == [
        ("answer order order-009", True), ("deliver order order-001", True), ("deliver order order-002", False)]
    stopped = measure(line(10, "platform_warning"), now=now)
    assert stopped["next"][0]["task"] == "take the offer down" and stopped["next"][0]["late"]
    assert not measure(line(10, "platform_warning"), line(11, "offer_down"), now=now)["next"]


def test_a_requested_refund_is_the_next_task_and_the_sale_stops_counting():
    m = measure(sale(1, steps=("delivered", "settled", "refund_requested")))
    assert m["settled_unrelated"] == 0 and [t["task"] for t in m["next"] if "order" in t["task"]] == ["refund order order-001"]


@pytest.mark.parametrize("rows", [
    [line(1, "paid", order="o1", amount="19.00", currency="USD", buyer="unrelated", note="ana@example.com")],
    [line(1, "question", order="+1 813 555 0100")],
    [line(1, "paid", order="o1", amount="-19", currency="USD", buyer="unrelated")],
    [line(1, "paid", order="o1", amount="NaN", currency="USD", buyer="unrelated")],
    [line(1, "paid", order="o1", amount="19", currency="USD")],
    [line(1, "delivered", order="o1")],
    [line(-1, "visits", count=1)],
    [line(24 * 365 * 9, "visits", count=1)],
    [line(1, "sold")],
    [line(1, "offer_live")],
    [line(1, "answered", order="o1")],
    sale(1) + [line(30, "settled", order="order-001")],
    sale(1, ref="same-receipt") + sale(2, ref="same-receipt"),
])
def test_a_log_that_cannot_be_trusted_is_refused(rows):
    with pytest.raises(pr.LogError):
        measure(rows)


def test_no_evidence_record_before_the_window_closes_or_the_money_settles():
    with pytest.raises(pr.LogError, match="still open"):
        pr.result_body(measure(sale(1), now=START + timedelta(days=3)), packet="p", reviewed_by="op")
    with pytest.raises(pr.LogError, match="not settled"):
        pr.result_body(measure(sale(1, steps=("delivered",))), packet="p", reviewed_by="op")


async def _submit(measured, reviewed_by):
    import app as app_module
    from tests.evidence_helpers import operator_context
    from tests.test_validation_results import _refined_packet
    packet = await _refined_packet()
    body = pr.result_body(measured, packet=packet.id, reviewed_by=reviewed_by)
    return await app_module.record_validation_result(app_module.ValidationResultRequest(**body), context=operator_context())


@pytest.fixture
def ledger(tmp_path):
    from services.ledger import DecisionLedger, reset_shared_instances, set_shared_instances
    set_shared_instances(ledger=DecisionLedger(path=str(tmp_path / "ledger.jsonl")))
    yield
    reset_shared_instances()


@pytest.mark.parametrize("rows, reviewed_by, qualifies", [
    ([sale(1), sale(2), sale(3)], "offline-test-operator", True),
    ([line(48, "visits", count=150)], "offline-test-operator", True),       # a bad result is evidence too
    ([sale(1), sale(2), sale(3)], None, False),                             # nobody opened the receipts
    ([sale(1), sale(2), sale(3)], "someone-else", False),                   # not the person who submits
])
async def test_the_record_is_accepted_and_counts_only_when_the_submitter_reviewed_it(ledger, rows, reviewed_by, qualifies):
    out = await _submit(measure(*rows), reviewed_by)
    assert out["success"] and out["qualifies_external"] is qualifies


def test_the_runbook_and_the_script_agree():
    text = (PILOT / "README.md").read_text()
    rows = [json.loads(r) for r in re.search(r"```json\n(.*?)```", text, re.S)[1].splitlines()]
    m = pr.measure(pr.parse(map(json.dumps, rows)), pr._when("2027-02-01T00:00:00+00:00"))
    assert m["completed_unrelated"] == 1 and m["settled_cents"] == 1900
    assert all(f"`{event}`" in text for event in pr.EVENTS)
    assert f"{pr.WINDOW.days} days" in text and f"{pr.TARGET_BUYERS} or more unrelated" in text
    assert f"{pr.MIN_VISITS} or more page visits" in text


def test_the_kits_arithmetic_is_right():
    kit = (PILOT / "KIT.md").read_text()
    assert round(2400 * 12 / 52) == 554 and "$554" in kit
    assert -(-554 // 80) == 7 and 2400 / 80 == 30 and 2400 / 150 == 16
    assert round(15 * 365 / 14) == 391 and "391%" in kit
    assert round(5 + 0.02 * 195, 2) == 8.90 and round(8.90 * 12, 2) == 106.80 and "$106.80" in kit
    assert 2400 * 12 * 25 == 720_000 and "$720,000" in kit


def test_the_script_refuses_a_bad_file_and_writes_nothing(tmp_path, capsys):
    log = tmp_path / "log.jsonl"
    log.write_text("not json\n")
    assert pr.main([str(log)]) == 2 and "line 1" in capsys.readouterr().err
    assert [p.name for p in tmp_path.iterdir()] == ["log.jsonl"]
