# External action enforcement and remaining proof

The supported X write adapter now validates one exact human-approved act at its
raw transport boundary. `LIVE=true`, a provider key, a scheduler job, a successful
model response and a draft approval are readiness or preparation, never authority.
The default remains disarmed. This document describes tested local behavior; it
does not certify a live account, provider billing or production readiness.

## Inventory and boundaries

| Path | Final boundary or inert behavior |
| --- | --- |
| X post, reply, quote | `XClient.create_tweet` → `_execute_write` → `authorize_write` → `CapabilityService.validate_and_consume`; complete payload includes text, kind, reply/quote target and media IDs |
| Like, unlike, repost, follow, DM | The same boundary, with exact action, tweet/user target and DM text; individual feature flag must remain enabled |
| Media upload | Separate `write.upload_media` grant binds canonical file resource, immutable byte hash, size, category and account; no automatic upload-plus-post batch |
| Scheduled social jobs and draft execution | Call guarded facades; absent exact grant, lane, trace and approved pricing state, they cannot write |
| LinkedIn and Mastodon | Existing unimplemented stubs stay dry; they consume no grants |
| SMS | `send_sms` refuses even with credentials; dashboard preparation remains available; inbound signed command processing does not authorize an outbound SMS |
| Hosted chat and embeddings, including shadow mode | Refuse billed outbound transport and retain local/template/hash fallbacks; selecting a paid provider is not a spending grant |
| Local model calls | Existing loopback-only address validation, disabled redirects/proxies and model restrictions remain; no remote fallback |
| WealthMachine bridge | Separate authenticated analysis contract; it creates assessments and confers no publication, spending or execution authority |
| Campaign/recipient export, email sending, purchases, credential rotation, account creation, unfollow, delete, deployment API | No supported application write implementation was found or added. Existing Replit scripts are manual environment entrypoints, not autonomous deployment hooks |

`tests/test_no_side_effect_bypass.py` inventories every recognized application and
raw write call, private transport access, network SDK imports and live adapter
declarations. It includes the raw X module rather than exempting it. New methods
and direct calls fail CI until the inventory and enforcement are reviewed. This
is an accidental-bypass control, not a sandbox against arbitrary hostile Python
code or a compromised host.

## Exact payload and account

`services/publish_authority.publish_payload` defines the canonical publication:

```json
{"text":"exact approved content","kind":"post","in_reply_to":null,"quote_to":null,"media_ids":[]}
```

The human-approved `execution_scope` binds its SHA-256 hash, action, resource type
and ID, platform, account lane, authenticated account ID, target, cost, currency,
use limit, validity window and trace. A top-level post targets the authenticated
account. Replies and quotes target the exact external post. Only the actual
`self_id` read from the configured X client supplies the execution account; caller
metadata cannot substitute another account.

The transport object is captured with the payload, then rechecked immediately
before invocation. Every raw closure uses that captured object. Media bytes are
read once into a bounded snapshot and the identical bytes are sent; the platform
cannot reopen an altered file after hashing.

## Unknown pricing blocks execution

The current adapter only supports operator-attested **zero incremental provider
cost**. A billing plan or existing API key alone cannot prove that a write is free.
The same exact approval must contain this bounded schema at `payload.cost_attestation`:

```json
{
  "schema_version": "provider-cost.v1",
  "platform": "x",
  "action_type": "publish_post",
  "account_id": "EXACT_AUTHENTICATED_ACCOUNT_ID",
  "currency": "USD",
  "incremental_cost_ceiling": 0.0,
  "pricing_reference": "OPERATOR_SUPPLIED_CURRENT_ACCOUNT_PRICING_REFERENCE",
  "valid_until": "EXACT_APPROVED_END_TIME_OR_LATER"
}
```

The operator decision digest covers this object. Missing, malformed, expired,
out-of-scope or positive-cost attestations block before grant consumption. The
final reservation check repeats validation. Grant metadata cannot supply or
override it. It is human attestation, not automated billing verification; current
provider terms and actual account billing remain a human preflight requirement.
Nonzero-cost social, SMS and hosted-model transports are deliberately unsupported.

## Consumption, races and uncertain outcomes

The canonical capability service consumes authority in durable SQLite state after
checking ledger, safety, exact scope, revocation, receipts, use count and cost.
`prepared_authority` verifies that same reservation again after the preparation
receipt: recomputed scope digest, exact consumed use, decision/issuance/consumption
receipts, revocation, current lane, pricing, approval and safety. It does not mint
or consume a second authority object. Feature flags, breaker state, authenticated
account and captured transport are checked immediately before the raw call.
The reservation holds the same SQLite transaction used by revocation through the
single raw callback. A revoke that commits first prevents dispatch. A revoke
ordered after execution acquires this reservation waits behind the in-flight
attempt. Failure handlers run after releasing the transaction, and disarm before
any potentially blocking revoke. Slow SDK calls can delay revocation completion;
they do not restore authority or permit a second blind attempt. Unknown receipts
also block remaining batch uses even if SQLite revocation is delayed.

There are no automatic write retries. The execution ledger distinguishes:

- `succeeded`: transport acknowledgment established the requested effect;
- `definitely_not_executed`: the transport was never called;
- `unknown`: timeout, cancellation, exception or missing/negative acknowledgment.

Reactions require the exact expected `liked`, `retweeted` or `following` boolean.
DMs require a valid event/ID reference. Post and media references must already be
nonempty strings or positive integers; missing values, booleans and containers
cannot become fabricated IDs through string conversion. Arbitrary truthy responses
are unknown, never evidence of success. No ledger write is inserted between the
final reservation/readiness checks and raw callback invocation.

Each receipt has an execution ID, grant, action/resource/target, lane/account,
trace, complete payload hash, declared cost/currency and available remote result
reference. A timeout cannot cancel a request already accepted by the platform.
Unknown outcomes preserve consumed authority, revoke the grant and disarm; the
operator must reconcile platform state and provide fresh authorization. A late
acknowledgment may append evidence but never restores authority or triggers a retry.

This local ordering is not an atomic transaction with the platform. Revocation
after execution starts cannot unsend a remote operation. The host, provider SDK and platform
remain trust boundaries; no live platform run was performed in this stage.

## Verification and rollback

Offline tests cover all nine action classes against no/invalid/revoked/expired
grants, disarming, crisis and ledger failure; exact-once execution; account/lane/
trace/payload mismatches; concurrency; changes after preparation; receipt failure;
timeout; negative acknowledgments; pricing refusal and private-client bypass.
All external clients are fakes and test networking is isolated.

This stage depends on the exact-grant authority corrections. Revert this stage
with `LIVE=false` and all outbound features disabled; do not re-enable legacy
grants or roll back authority SQLite/ledger files to restore spent permission.
Existing incomplete approvals need a new exact human decision. No production
data migration, key change, live action, merge or deployment is part of this work.
