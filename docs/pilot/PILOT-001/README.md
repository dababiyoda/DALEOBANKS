# PILOT-001: sell the starter kit to three strangers

Status: **PREPARED, NOT AUTHORIZED.** Nothing here is live. No page, payment account or buyer exists. Revenue, demand
and external evidence are zero.

`docs/FIRST_LOOP.md` chose the offer. This folder is what a person needs to run it, and what someone else needs to take
over a step.

| File | What it is |
|---|---|
| `KIT.md` | First draft of the product |
| `OFFER_PAGE.md` | Text for the page |
| `MESSAGES.md` | Text for every message to a buyer |
| `scripts/pilot_report.py` | Reads the log; says what is late and what was measured |

## The founder's decisions

1. **Is `KIT.md` good enough to sell under your name?** It is a draft. Read it, fix it, or reject it.
2. **Price.** $19 is a hypothesis.
3. **Seller, payment account and page host.** You open these yourself. Never put a password or key in this repository or in a chat.
4. **The thresholds below.** Change them before the page is live, here and in the script. Never after.
5. **Go or no-go.** Before "go", ask someone qualified about sales tax on digital goods, the refund terms, and the seller's name on the page.

Merging this folder authorizes none of these.

## What is measured

| Measure | Value |
|---|---|
| Window | 14 days from the moment the page is live |
| **Success** | 3 or more unrelated buyers paid, the payment settled, they confirmed receipt, and they kept the kit |
| **Mixed** | 1 or more unrelated buyers paid, but fewer than 3 completed |
| **Negative** | No unrelated buyer, with 100 or more page visits |
| **Inconclusive** | No unrelated buyer, with fewer than 100 visits. This says nothing about the offer; too few people saw it |
| **Failure** | Any stop condition |
| Machine spending | $0 |

A friend, relative or colleague who buys is logged as `known`, and is reported but never counted. Three sales show that
three strangers paid. They do not show a market.

**Stop at once** and take the page down after a complaint that the page or kit misleads, a warning from a platform or
payment company, or the founder's word.

## Handoffs

Every step belongs to the founder until they give it to someone by name. The last column says which steps can be given.

| # | Starts when | Do this | Done when the log has | Time limit | If it goes wrong | Can be given away |
|---|---|---|---|---|---|---|
| 1 | Founder says go | Publish the approved page, word for word. Buy one kit as a test, then refund it; do not log it | `offer_live` | None | Page differs from the approved text: take it down | Yes, except the go |
| 2 | Each day the page is live | Copy the total visit count | `visits` | Daily | No counter: a pilot without sales will be inconclusive | Yes |
| 3 | A payment arrives | Check it in the payment account. Give it an order label such as `order-001` | `paid` | Same day | Amount wrong or suspicious: refund, do not deliver | Yes, view-only access |
| 4 | `paid` | Send the kit with message 1 | `delivered` | 24 hours | It bounces: use the receipt's contact once, then refund | Yes |
| 5 | 72 hours after delivery, no word from the buyer | Send message 2, once | `confirmed`, when they reply | None | No reply: leave it unconfirmed. Never assume receipt | Yes |
| 6 | A buyer asks something | Answer from the kit, or send message 3 for a personal question | `question`, then `answered` | 24 hours | Unsure: ask the founder | Yes, except personal questions |
| 7 | A buyer asks for a refund | Refund in full; no argument. Send message 4 | `refund_requested`, then `refunded` | 24 hours | Refund fails: founder contacts the payment company | Founder only, unless they grant refund rights |
| 8 | A complaint or a warning | Take the page down first, then tell the founder | `complaint` or `platform_warning`, then `offer_down` | At once | Unsure whether it counts: it counts | Anyone may stop. Only the founder may restart |
| 9 | The payment company shows the money as available | Match it to the order | `settled` | None | Disputed: do not mark it settled | Yes |
| 10 | Day 14 | Take the page down. Open every receipt and check it | `offer_down` | Same day | A receipt is missing: the order does not count | Taking it down, yes. The receipt check, founder only |
| 11 | 7 days after closing | File the result (below), including a bad one | A result ID | 1 day | Intake refuses it: fix the log, not the result | Founder only |

## The log

One JSON object a line, in a private file **outside this repository**. Never write a buyer's name, email or phone
number; the script refuses the line. `ref` points to the receipt, message or page that proves the line.

```json
{"at": "2027-01-04T09:00:00-05:00", "event": "offer_live", "ref": "page-v1"}
{"at": "2027-01-05T21:00:00-05:00", "event": "visits", "count": 41}
{"at": "2027-01-06T10:12:00-05:00", "event": "paid", "order": "order-001", "ref": "txn-a1", "amount": "19.00", "currency": "USD", "buyer": "unrelated"}
{"at": "2027-01-06T15:30:00-05:00", "event": "delivered", "order": "order-001", "ref": "sent-a1"}
{"at": "2027-01-07T08:00:00-05:00", "event": "confirmed", "order": "order-001", "ref": "reply-a1"}
{"at": "2027-01-08T08:00:00-05:00", "event": "settled", "order": "order-001", "ref": "payout-a1"}
```

These lines are an example, not a record. Other events: `question`, `answered`, `refund_requested`, `refunded`,
`complaint` (with `"misleading": true` or `false`), `platform_warning`, `offer_down`.

```bash
python -m scripts.pilot_report LOG.jsonl                      # what is late, what was measured
python -m scripts.pilot_report LOG.jsonl --packet PACKET_ID   # draft of the evidence record, after closing
```

`--reviewed-by YOUR_OPERATOR_ID` states that you opened every receipt. Use it only when that is true. It must match
the account that then submits the output to `POST /api/validation-results`. The script itself submits nothing.

## What this does not prove

The tests run this path with invented orders. They show that the arithmetic and the evidence rules work. They do not
show that anyone wants the kit.
