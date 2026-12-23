# Exact human authority and recovery limits

The operator decision, issued grant, consumed use and external attempt are separate
records. Preparing or approving a request never enables LIVE or executes it.
Legacy approvals without a complete immutable execution scope cannot issue usable
authority. A repaired deployment must obtain new exact decisions for those acts.

## Human decision

`services/operator_line.py` requires an authenticated operator identity and an exact
request code or full ID for YES and EDIT. A bare YES never approves, including P1.
Stale edit codes never fall through to another pending request. A short-code
collision across history requires the full ID. The decision receipt binds the
operator and canonical request digest, including payload and pricing attestation.

Pending and held requests expire. Identical nonempty pending payloads collapse.
The private approval inbox ranks P1 first, then oldest, and exposes overflow,
expiration, actual median latency, strongest objection and full escaped payload.
Overflow and silence remain pending or expired states, never approval. Dashboard
buttons address the immutable full ID. Preparation makes no outbound notification.

Signed inbound SMS also requires the configured sender, a valid MessageSid and
durable one-delivery admission. The message ID is reserved before a command is
processed and reconciled against its ledger receipt. Crash recovery requires a new
signed message naming the exact request; it never retries a bare approval against
another item. The webhook returns empty TwiML and cannot send an outbound SMS.

## Immutable scope and consumption

`services/execution_scope.py` validates a strict, frozen scope: action, resource
type/ID, platform, lane, authenticated account, target, full canonical payload hash,
use ceiling, cumulative cost ceiling/currency, validity window and trace. Unknown
fields, non-finite costs, ambiguous identifiers and invalid windows fail closed.

`services/authority_state.py` uses SQLite `BEGIN IMMEDIATE` to serialize issue,
consume and revoke across the supported local processes. One approval cannot issue
a fresh replacement grant. Issuance may narrow an approved limit, never widen it.
The durable row and the object-store projection must agree with the original human
decision and grant-issuance receipts. Stored scope is rehashed rather than trusted.
Consumption receipts reconcile both sequential use counts and cumulative spend.
Deleting the ledger, rolling back a cost counter, altering the stored scope, or
reviving a revoked projection cannot restore permission.

`CapabilityService.validate_and_consume` rechecks ledger and safety after waiting
for the SQLite lock and immediately before consuming. The supported external
adapter repeats checks under the execution reservation described in
`EXTERNAL_ACTION_ENFORCEMENT.md`. Grant consumption is not proof of remote success.
Uncertain remote outcomes retain authority consumption, disarm and require review.

## Arming and health

Every process starts disarmed, regardless of an old LIVE environment value.
Authenticated admin arming must read every required safety state successfully.
Only literal boolean clearance passes; a string such as `"false"` never arms.
Receipt or broadcast failure during the arming ceremony restores LIVE=false.
Machine code can disarm without permission, including during a ledger outage.

The public health endpoint remains only liveness. Authenticated safety reports
known unsafe state as false and missing, empty or unreadable ledger/safety state as
unknown. Reads do not repair the ledger, reset a breaker, arm or mint authority.
Insecure placeholder operator/JWT credentials are refused. Legacy mutable steering
routes and the approval inbox require operator authentication.

## Proof and residual risks

Regression tests cover HTTP authorization, replayed SMS/edit commands, historical
code collisions, expired and overflowing queues, every scope field, total cost,
concurrent threads and processes, missing/tampered records, receipt-write failure,
malformed LIVE, lock-wait safety changes and arming failure. Static checks pin known
self-arming and direct-client seams. Passing these tests does not prove live
account readiness, provider pricing, human credential custody or host integrity.

The existing object snapshot store remains a single-writer deployment component.
SQLite serializes authority but does not turn the whole application into a
distributed system. Ledger appends use Linux advisory file locks and fsync. A host
administrator able to replace both records and all receipts remains outside this
local tamper-evidence boundary; no remote immutable anchor is claimed. Do not
restore old ledger or authority files to recover consumed permission.

Rollback is to leave the draft unmerged, or revert after explicit review while
disarmed. Preserve receipts and spent/revoked authority. No production migration,
credential change, merge, deployment, real grant issuance or external act is part
of preparing this change.
