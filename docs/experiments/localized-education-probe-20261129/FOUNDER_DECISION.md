# EXPERIMENT-001: the one decision

**Status: DISARMED. Nothing below has been authorized, minted or executed.**
This page brings the prepared probe (`README.md`, same folder) to one decision.
Each value is copied from the frozen artifacts; the hashes are what will be enforced.

## What you would authorize

| Item | Exact value |
|---|---|
| Act | One post on X. No thread, link, media, reply, DM, like, follow or edit |
| Account | `@DaLeoBanks`, **your existing authentic account**. You confirm the numeric ID (below) |
| Content | `post.txt`, 253 code points, Spanish, educational, ends "Educación general; no asesoría financiera." |
| Content sha256 | `d644e60f8f96463a9f7a2f19bd08588fcd0e4a231ada49a6e70c8e5bd8b953a5` |
| Execution payload sha256 | `34c9b81c0cea5bb6623a1c611b35dc4d5206043fe8781d81e72d1a98514b61ff` |
| Audience | Adults who voluntarily see the account and read Spanish. No targeting and no inferred traits |
| Timing | A UTC window **you choose**; one use; it expires unused |
| Maximum cost | USD 0.00. It must be backed by your signed `provider-cost.v1` attestation; unknown pricing is refused |
| Expected evidence | Public replies and objections observed at about 24h and 72h after a verified publication receipt |
| Success | ≥3 substantive replies from distinct people, **or** ≥2 requests for a deeper resource, **or** ≥1 testable objection, with no trust harm |
| Failure / negative | Zero substantive response at 72h is a valid **negative** result and is recorded. Advice confusion or trust harm counts as failure or mixed |
| Recovery | Any failure disarms the organ and spends the grant. Nothing is retried. An unknown outcome is reconciled by checking X before any new grant. Deletion needs a separate decision |

## What the machine has already proven, with no real account

`tests/test_experiment_001_rehearsal.py` publishes this exact text, under a real grant, to a
simulated X provider. Each answer is told apart in the ledger:

| Provider answer | Recorded as | Response |
|---|---|---|
| Success | `succeeded`, with post id | Stays armed; one receipt |
| 403 duplicate, 429 rate limit | `refused` (`provider_http_403` / `_429`) | Disarm; grant spent; no retry |
| 503, timeout, connection reset after send | `unknown` | Disarm; grant spent; reconcile before anything else |
| Malformed acknowledgment | `unknown` | Same |
| Duplicate delivery of the same act | Second attempt `definitely_not_executed` | The platform is called once |

This is **readiness**, not evidence about the audience. No ValidationResult comes from it.

## Your steps, in order

1. **Credentials: never in chat or the repository.** On the machine that will run DALEOBANKS,
   put `X_API_KEY`, `X_API_SECRET`, `X_ACCESS_TOKEN`, `X_ACCESS_SECRET` and `X_BEARER_TOKEN`
   into its secret store or environment.
2. **Confirm identity (read-only):** run `LIVE=false python -m scripts.verify_x_identity`.
   It makes one `get_me` read and prints the numeric account ID. It refuses to run if armed
   and never prints a secret.
3. **Tell me** that ID, the lane name, the UTC window, and your zero-cost pricing reference.
   I freeze the complete execution scope and refresh approval request `ES01` with the diff.
4. **Approve** that exact scope with `YES <code>` as the authenticated operator. Arm through
   the arming ceremony. Execute once. A fresh approval is required if anything changed.
5. **At 72h:** review the captures and attest the ValidationResult through authenticated
   intake. Only then does it count as external evidence.

## Blocking prerequisites (from `preflight.json`), all yours

See `preflight.json` → `blocking_prerequisites`. Steps 1–3 resolve them; none can be
resolved by the machine.
