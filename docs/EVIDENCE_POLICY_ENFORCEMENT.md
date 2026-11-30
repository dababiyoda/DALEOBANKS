# Evidence policy at proposal and learning boundaries

This stage extends the existing policy, not the institution's external authority.
The imported measurement-truth repair remains attributed to draft PR #89, commit
`a8b00b92b6bb87d5ff274bbc106395bf94fca51d`; it is a dependency for review and has
not been merged or activated by this work.

## Work admission

The anti-cathedral evaluator is mandatory at:

- experiment-arm proposal and application (`services/digest.py`);
- goal-change proposal and application (`services/planner.py`);
- task admission in weekly planning, including unknown categories;
- approved read-only sensing-seed application (`services/perception.py`).

Default internal planning tasks are internal expansion. With no receipt-backed
external observation in the current evidence window, they remain in
`blocked_tasks`. Repair, essential-asset preservation, and bounded evidence
preparation remain permitted classifications. A policy decision never supplies
external-action authority. Unknown categories and audit-write failure deny work.
Planning failure returns no runnable fallback tasks.

These are the known high-risk promotion seams, not a Python sandbox. AST checks
pin the policy calls in these methods and behavioral tests exercise denial.
A new promotion seam requires a policy check and a regression case. A caller
misclassifying arbitrary work as repair remains an operator/reviewer concern;
category names do not prove the existence of a defect or approved experiment.

## Evidence and performance

Only Stage 1 receipt-backed, operator-attested external results with raw
references, completed windows, finite positive quality and non-empty measured
outcomes enter the evidence window. Shadow/simulation, unreferenced legacy rows,
model consensus and altered records do not. Evidence references are not
independent payment verification; that limitation remains visible.

Tier weights remain payment 1.0, commitment 0.8, conversation 0.6, engagement 0.4
and observation 0.2. A ledger failure or constitutional violation makes the gate
zero. Unavailable state is unknown with gate zero. Raw J stays diagnostic;
analytics computes the institutional score from J excluding fame, multiplied
by evidence quality and the constitutional gate. Qualified closure and evidence
metrics are also zero under a failed gate. Corpus counts remain observable
historical facts, not performance credits.

A global evidence window does not authenticate an unrelated strategy score.
`Selector.record_outcome` requires a `validation_result_id` naming qualified
observations whose metadata `learning_arm` names that exact bandit arm. It
rechecks current state and records `learning_result_applied`; the same result
cannot reward the same arm twice. `qualified_reward` or `goal_j_without_fame`
is bounded and weighted by that result's evidence quality. Raw `j_score` alone
cannot train the strategy. Negative, failure and inconclusive results count as
observed trials with zero positive reward; missing results are not fabricated
failures. Per-tweet arm rewards similarly require a matching `tweet_id` in the
result metadata or an exact `tweet:<id>` evidence reference. Reading old stored
arm logs cannot bypass current evidence/health checks.

Result intake with an explicit known `metadata.learning_arm` supplies an
internal classification reward (success 1, mixed 0.5, otherwise 0); the selector
rechecks and quality-weights it. This updates no grant, LIVE state, schedule or
external adapter. It deliberately stops legacy analytics-only feedback from
promoting a strategy. The first real experiment must carry the actual result and action
references into the observation record. No simulated learning is reported as
market validation.

## Reflection is a hypothesis, not observed truth

Model and template reflections are preserved as `reflection_hypothesis` action
records with ledger hashes. They are not automatically inserted into promoted
improvement-note memory. Reflection inputs are fenced as untrusted data and
outputs pass the existing firewall guard. Failure to write the receipt prevents
candidate admission. Internal weekly-plan summaries are similarly retained as
internal activity, not evidence or a learned lesson.

## Retention and attention

Negative retention is retained negative/failure IDs divided by the negative/
failure IDs named by ledger receipts. It is not the fraction of results that
were negative. Missing records are reported by ID, with `null` retention when
there is no ledgered denominator. Negative-result share remains separate.
Metrics also expose evidence tiers, classifications, unverified records, killed
and deferred episodes, pending/held founder decision load, actual median decision
latency, expired approvals, rejection reasons and prevention counts.

## Limits and rollback

The current object store remains a single-process snapshot writer. The bandit
posterior is reconstructed from receipt-backed observations in the current
evidence window when the selector is created; stale, missing or unsafe evidence
is not promoted during recovery. No distributed writer, production migration
or live experiment has been tested. Revert this stage and leave the draft unadopted to roll back.
Restoring reward from unverified internal prose would reintroduce the defect
this stage controls and requires explicit review.
