"""Lightweight data models used by the in-memory store for tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, UTC
from typing import Any, Dict, List, Optional
import uuid


def _uuid() -> str:
    return str(uuid.uuid4())


def _approval_code() -> str:
    """Short human-friendly code the operator types back (no ambiguous chars)."""
    import secrets

    alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(4))


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class Tweet:
    """Tweet records with engagement metrics."""

    id: str
    text: str
    kind: str  # proposal|reply|quote
    topic: Optional[str] = None
    hour_bin: Optional[int] = None
    cta_variant: Optional[str] = None
    intensity: Optional[int] = None
    ref_tweet_id: Optional[str] = None
    created_at: datetime = field(default_factory=_utcnow)
    likes: int = 0
    rts: int = 0
    replies: int = 0
    quotes: int = 0
    authority_score: float = 0.0
    j_score: Optional[float] = 0.0
    predicted_j: Optional[float] = None  # simulator forecast at publish time


@dataclass
class Action:
    """Action logs for all system activities."""

    id: str = field(default_factory=_uuid)
    kind: str = ""
    meta_json: Optional[Dict[str, Any]] = None
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class PilotAcceptance:
    """Records of pilots that were accepted by stakeholders."""

    id: str = field(default_factory=_uuid)
    pilot_name: str = ""
    accepted_by: Optional[str] = None
    scope: Optional[str] = None
    accepted_at: datetime = field(default_factory=_utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ArtifactFork:
    """Records of artifacts created or forked from agent outputs."""

    id: str = field(default_factory=_uuid)
    artifact_name: str = ""
    source_url: Optional[str] = None
    platform: Optional[str] = None
    forked_at: datetime = field(default_factory=_utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CoalitionPartner:
    """Organizations or individuals that joined coalition efforts."""

    id: str = field(default_factory=_uuid)
    partner_name: str = ""
    partner_type: Optional[str] = None
    joined_at: datetime = field(default_factory=_utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Citation:
    """External citations attributed to the agent's work."""

    id: str = field(default_factory=_uuid)
    source_title: str = ""
    url: Optional[str] = None
    context: Optional[str] = None
    cited_at: datetime = field(default_factory=_utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class HelpfulnessFeedback:
    """Feedback captured about the agent's helpfulness."""

    id: str = field(default_factory=_uuid)
    channel: str = ""
    rating: float = 0.0
    comment: Optional[str] = None
    reference_id: Optional[str] = None
    captured_at: datetime = field(default_factory=_utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class KPI:
    """KPI tracking over time."""

    id: str = field(default_factory=_uuid)
    name: str = ""
    value: float = 0.0
    period_start: datetime = field(default_factory=_utcnow)
    period_end: datetime = field(default_factory=_utcnow)


@dataclass
class Note:
    """Improvement notes and reflections."""

    id: str = field(default_factory=_uuid)
    text: str = ""
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class FollowersSnapshot:
    """Daily follower count snapshots."""

    ts: datetime = field(default_factory=_utcnow)
    follower_count: int = 0


@dataclass
class Redirect:
    """Tracked redirect links for revenue measurement."""

    id: str = field(default_factory=_uuid)
    label: str = ""
    target_url: str = ""
    utm: Optional[str] = None
    clicks: int = 0
    revenue: float = 0.0


@dataclass
class ArmsLog:
    """Multi-armed bandit experiment logs."""

    id: str = field(default_factory=_uuid)
    tweet_id: Optional[str] = None
    post_type: str = ""
    topic: Optional[str] = None
    hour_bin: Optional[int] = None
    cta_variant: Optional[str] = None
    intensity: Optional[int] = None
    sampled_prob: float = 0.0
    reward_j: Optional[float] = None
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class SensedEvent:
    """Events captured during the perception scan."""

    id: str = field(default_factory=_uuid)
    source: str = ""
    kind: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)
    counts: Dict[str, int] = field(default_factory=dict)
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class Relationship:
    """Durable social memory: one record per account the agent interacts with."""

    id: str = ""  # platform user id (or handle when no id is available)
    handle: Optional[str] = None
    platform: str = "x"
    interaction_count: int = 0
    first_interaction_at: datetime = field(default_factory=_utcnow)
    last_interaction_at: datetime = field(default_factory=_utcnow)
    sentiment_score: float = 0.0  # running average in [-1, 1]
    topics: List[str] = field(default_factory=list)
    kinds: Dict[str, int] = field(default_factory=dict)  # interaction kind -> count


@dataclass
class Conversion:
    """A real, recorded revenue event (vs. the legacy click estimate)."""

    id: str = field(default_factory=_uuid)
    redirect_id: Optional[str] = None
    value: float = 0.0
    currency: str = "USD"
    source: str = "webhook"
    occurred_at: datetime = field(default_factory=_utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class DiscoveryProposal:
    """A proposed addition to the agent's perception seeds, pending human review."""

    id: str = field(default_factory=_uuid)
    kind: str = ""  # "influencer" | "keyword"
    value: str = ""
    evidence: Dict[str, Any] = field(default_factory=dict)
    status: str = "pending"  # pending | approved | rejected
    created_at: datetime = field(default_factory=_utcnow)
    decided_at: Optional[datetime] = None
    actor: Optional[str] = None


@dataclass
class GoalProposal:
    """A proposed OKR adjustment from the planner, pending human review."""

    id: str = field(default_factory=_uuid)
    proposal: Dict[str, Any] = field(default_factory=dict)
    rationale: str = ""
    status: str = "pending"  # pending | approved | rejected
    created_at: datetime = field(default_factory=_utcnow)
    decided_at: Optional[datetime] = None
    actor: Optional[str] = None


@dataclass
class ContextPacket:
    """One sensed item distilled into a structured, sanitized decision packet.

    Every sensor (mentions, DMs, timeline, trends, articles, self-signals)
    speaks this one language before anything reaches the instinct engine,
    selector, or generator — raw external text never travels as prompt sludge.
    """

    id: str = field(default_factory=_uuid)
    source: str = ""  # mention | dm | timeline | trend | article | self_signal
    raw_ref: str = ""  # id/url of the underlying item
    actor: Optional[str] = None
    topic: Optional[str] = None
    text: str = ""  # sanitized content (firewall-cleaned)
    claims: List[str] = field(default_factory=list)
    stakes: str = "low"  # low | medium | high
    incentives: Optional[str] = None
    human_cost: Optional[str] = None
    system_failure: Optional[str] = None
    evidence_needed: bool = False
    risk: float = 0.0  # injection/reputation risk in [0, 1]
    recommended_action: Optional[str] = None
    confidence: float = 1.0
    provenance: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class ApprovalRequest:
    """A request for operator judgment, answered by SMS or the dashboard.

    ``YES <code>`` approves exactly this request — approval never widens
    standing autonomy. A bare ``YES`` is honored only when exactly one P1
    request is pending; otherwise the code is mandatory.
    """

    id: str = field(default_factory=_uuid)
    code: str = field(default_factory=_approval_code)
    kind: str = ""  # "publish" | "identity_gate" | "instinct" | ...
    priority: str = "P2"  # P1 (urgent, bare-YES eligible) | P2 (code required)
    summary: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)
    rationale: str = ""
    strongest_objection: str = ""  # the best argument against approving
    status: str = "pending"  # pending | approved | rejected | edited | held | expired
    created_at: datetime = field(default_factory=_utcnow)
    expires_at: Optional[datetime] = None  # stale requests close automatically
    decided_at: Optional[datetime] = None
    decided_via: Optional[str] = None  # "sms" | "dashboard"
    # sha256 of exactly what the human approved (kind, summary, payload),
    # fixed at decision time. A grant may mint only while the request
    # still hashes to this value: the approved intent is immutable.
    approved_digest: str = ""
    decided_by: str = ""


@dataclass
class CapabilityGrant:
    """The executable authorization artifact: a single-purpose, exactly
    scoped, expiring, revocable permission minted from a human approval.
    Approval never widens standing autonomy — a grant authorizes one exact
    action against one exact resource, a bounded number of times, for a
    bounded window. Everything about its lifecycle is ledgered."""

    id: str = field(default_factory=_uuid)
    requester_identity: str = ""  # organ/service that asked
    approver_identity: str = ""  # human actor who said yes
    approval_request_id: str = ""  # the ApprovalRequest it was minted from
    action_type: str = ""  # e.g. "publish_post" | "send_dm" | "run_validation"
    exact_action: str = ""  # human-readable exact act authorized
    resource: str = ""  # exact resource id (draft id, packet id, lane id...)
    resource_type: str = ""
    platform: str = ""
    account_lane_id: str = ""
    account_id: str = ""
    target: str = ""
    payload_sha256: str = ""
    scope_digest: str = ""
    approval_digest: str = ""
    status: str = "active"
    named_targets: List[str] = field(default_factory=list)
    max_cost: float = 0.0
    currency: str = "USD"
    max_frequency: str = ""  # e.g. "1/day"; informational bound
    maximum_uses: int = 1
    uses_consumed: int = 0
    issued_at: datetime = field(default_factory=_utcnow)
    not_before: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    evidence_refs: List[str] = field(default_factory=list)
    policy_version: str = ""
    constitution_hash: str = ""
    risk_tier: str = "tier4"  # consequential by default
    rollback_note: str = ""
    revocation_status: str = "active"  # active | revoked
    revoked_at: Optional[datetime] = None
    revoked_by: str = ""
    revocation_reason: str = ""
    idempotency_key: str = field(default_factory=_uuid)
    trace_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SelfSignal:
    """An operator-supplied thought (OPINION command). A signal to weigh,
    never automatic doctrine."""

    id: str = field(default_factory=_uuid)
    text: str = ""
    source: str = "operator_opinion"
    topics: List[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class Idea:
    """A raw operator thought entering the idea refinery."""

    id: str = field(default_factory=_uuid)
    raw_text: str = ""
    thesis: str = ""
    audiences: List[Dict[str, Any]] = field(default_factory=list)
    risk_flags: List[str] = field(default_factory=list)
    status: str = "pending"  # pending | refined | archived
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class OpportunityPacket:
    """A business signal distilled for venture evaluation (wire contract —
    see services/venture_protocol.py)."""

    id: str = field(default_factory=_uuid)
    source: str = ""  # daleobanks sensor or "operator"
    source_ref: str = ""  # idea id, mention id, url...
    signal_type: str = "operator_thought"
    observed_pain: str = ""
    core_thesis: str = ""
    audience: str = ""
    cultural_context: str = ""
    language: str = "en"
    customer_segment: str = ""
    buyer_type: str = ""
    urgency: str = "medium"  # low | medium | high
    evidence: List[str] = field(default_factory=list)
    possible_offer: str = ""
    monetization_paths: List[str] = field(default_factory=list)
    risk_flags: List[str] = field(default_factory=list)
    smallest_validation_action: str = ""
    confidence: float = 0.5
    created_at: datetime = field(default_factory=_utcnow)
    status: str = "pending"  # pending | approved | rejected | sent | assessed


@dataclass
class VentureAssessment:
    """WealthMachineIntelligence's verdict on an OpportunityPacket."""

    id: str = field(default_factory=_uuid)
    opportunity_packet_id: str = ""
    go_no_go: str = "needs_more_evidence"  # go | defer | kill | needs_more_evidence
    opportunity_score: float = 0.0
    market_alignment: float = 0.0
    expected_roi: str = ""
    risk_level: str = "medium"  # low | medium | high
    legal_readiness: str = "unreviewed"
    product_hypothesis: str = ""
    pricing_hypothesis: str = ""
    validation_plan: List[str] = field(default_factory=list)
    monetization_paths: List[str] = field(default_factory=list)
    recommended_next_action: str = ""
    requires_human_approval: bool = True
    reasons: List[str] = field(default_factory=list)
    cases: List[Dict[str, Any]] = field(default_factory=list)  # adversarial cases
    # Provenance is part of the assessment, not an API-side footnote.  A
    # local scorer must never be remembered as WealthMachineIntelligence.
    execution_class: str = "UNCLASSIFIED"
    evidence_class: str = "UNVERIFIED"
    external_execution: bool = False
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class ValidationResult:
    """What the world said when an approved validation action ran.

    The terminal object of the institutional loop. Negative, mixed, and
    inconclusive results are first-class records — zero response is still
    a completed observation, not an absence."""

    id: str = field(default_factory=_uuid)
    idempotency_key: str = ""
    intake_hash: str = ""
    record_hash: str = ""
    raw_vault_id: str = ""
    provenance_status: str = "legacy_unverified"
    operator_attestation_receipt: str = ""
    schema_version: str = "1.1"
    opportunity_packet_id: str = ""
    venture_assessment_id: str = ""
    experiment_ref: str = ""
    capability_grant_id: str = ""
    account_lane_id: str = ""
    validation_type: str = ""  # content_probe | landing_page | interviews | waitlist
    hypothesis: str = ""
    intervention: str = ""
    observation_window_start: str = ""  # ISO timestamp
    observation_window_end: str = ""  # ISO timestamp
    success_threshold: str = ""
    failure_threshold: str = ""
    measured_outcomes: Dict[str, Any] = field(default_factory=dict)
    raw_evidence_refs: List[str] = field(default_factory=list)
    evidence_tier: str = "observation"  # payment|commitment|conversation|engagement|observation
    evidence_quality: float = 0.0  # [0, 1]
    confounders: List[str] = field(default_factory=list)
    result_classification: str = "inconclusive"  # success|failure|mixed|inconclusive|negative
    causal_note: str = ""
    economic_result: str = ""
    trust_result: str = ""
    next_decision: str = ""
    recorded_by: str = ""
    trace_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    signal_count: int = 0
    reply_quality: str = ""
    signup_count: int = 0
    paid_count: int = 0
    revenue_amount: float = 0.0
    objections: List[str] = field(default_factory=list)
    qualitative_notes: str = ""
    next_recommendation: str = ""
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class MediaAssetDraft:
    """A draft piece of media. Drafts never publish themselves — they wait
    in the approval queue like everything else with real-world consequences."""

    id: str = field(default_factory=_uuid)
    source_opportunity_packet_id: Optional[str] = None
    source_thought: str = ""
    account_lane: str = "main"
    platform: str = "x"
    language: str = "en"
    cultural_context: str = ""
    format: str = "post"  # post | thread | video_script | landing_page | interview_script | outreach_dm | newsletter
    title: str = ""
    draft_text: str = ""
    script: str = ""
    caption: str = ""
    hook: str = ""
    cta: str = ""
    disclosure_needed: bool = False
    risk_level: str = "low"  # low | medium | high
    approval_status: str = "pending"  # pending | approved | rejected | edited
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class SourceRecord:
    """A source discovered by the media system with durable provenance.

    Aggregators may discover a source, but cannot silently become the
    evidence for a consequential claim.  ``primary_source_url`` names the
    underlying source when ``discovery_source`` is an aggregator such as
    Feedly.
    """

    id: str = field(default_factory=_uuid)
    title: str = ""
    url: str = ""
    source_class: str = "public_discussion"
    discovery_source: str = "direct"
    primary_source_url: str = ""
    topic: str = ""
    publisher: str = ""
    published_at: Optional[datetime] = None
    retrieved_at: datetime = field(default_factory=_utcnow)
    content_hash: str = ""
    evidence_status: str = "DISCOVERED"
    contradiction_search_status: str = "NOT_RUN"
    risk_class: str = "tier1"
    raw_vault_ref: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ClaimRecord:
    """One explicitly classified claim and the sources supporting it."""

    id: str = field(default_factory=_uuid)
    statement: str = ""
    source_ids: List[str] = field(default_factory=list)
    evidence_class: str = "FACT"
    evidence_status: str = "SUPPORTED"
    confidence: float = 0.0
    contradiction_notes: List[str] = field(default_factory=list)
    uncertainty: str = ""
    risk_class: str = "tier1"
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class ContentRecord:
    """Canonical knowledge record behind one or more media artifacts."""

    id: str = field(default_factory=_uuid)
    content_type: str = "explainer"
    topic: str = ""
    thesis: str = ""
    claim_ids: List[str] = field(default_factory=list)
    source_ids: List[str] = field(default_factory=list)
    counterargument: str = ""
    daleobanks_position: str = ""
    uncertainty: str = ""
    evidence_status: str = "DRAFT"
    risk_class: str = "tier1"
    audiences: List[str] = field(default_factory=list)
    formats: List[str] = field(default_factory=list)
    localization_ids: List[str] = field(default_factory=list)
    funnel_destination: str = ""
    publication_receipt_ids: List[str] = field(default_factory=list)
    correction_ids: List[str] = field(default_factory=list)
    performance: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)
    status: str = "DRAFT"
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class LocalizedArtifact:
    """A local expression that retains the canonical claim/source set."""

    id: str = field(default_factory=_uuid)
    content_id: str = ""
    language: str = "en"
    region: str = "global"
    platform: str = "x"
    text: str = ""
    claim_ids: List[str] = field(default_factory=list)
    source_ids: List[str] = field(default_factory=list)
    material_facts_hash: str = ""
    disclosure: str = ""
    cultural_notes: str = ""
    status: str = "SHADOW"
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class PublicationReceipt:
    """Evidence of what a platform adapter did or would have done."""

    id: str = field(default_factory=_uuid)
    content_id: str = ""
    localized_artifact_id: str = ""
    account_id: str = ""
    platform: str = ""
    mode: str = "SHADOW"
    status: str = "SHADOW_COMPLETED"
    external_effect: bool = False
    post_id: str = ""
    content_hash: str = ""
    source_ids: List[str] = field(default_factory=list)
    claim_ids: List[str] = field(default_factory=list)
    authority_ref: str = ""
    idempotency_key: str = field(default_factory=_uuid)
    analytics_status: str = "NOT_APPLICABLE_SHADOW"
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class ContentExperiment:
    """Predeclared content experiment; shadow results are never outcomes."""

    id: str = field(default_factory=_uuid)
    content_id: str = ""
    hypothesis: str = ""
    audience: str = ""
    channel: str = ""
    expected_outcome: str = ""
    metric: str = ""
    budget: float = 0.0
    currency: str = "USD"
    duration: str = ""
    baseline: str = ""
    result: Dict[str, Any] = field(default_factory=dict)
    learning: str = ""
    next_decision: str = ""
    status: str = "SHADOW"
    evidence_class: str = "SIMULATION"
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class AccountLane:
    """A distinct, authentic publishing lane (brand/project/page). Never a
    fake person — identity types are validated by services/venture_protocol.py."""

    id: str = field(default_factory=_uuid)
    name: str = ""
    platform: str = "x"
    identity_type: str = "brand_account"
    purpose: str = ""
    audience: str = ""
    language: str = "en"
    cultural_context: str = ""
    allowed_topics: List[str] = field(default_factory=list)
    forbidden_topics: List[str] = field(default_factory=list)
    monetization_policy: str = "none"
    disclosure_policy: str = "always_disclose_sponsorships"
    posting_policy: str = "approval_required"
    approval_required: bool = True
    risk_level: str = "low"
    active: bool = False
    # Canonical Account Registry fields.  ``active`` remains as a historical
    # compatibility field; ``status`` is the authoritative lifecycle state.
    handle: str = ""
    region: str = "global"
    topic_lane: str = "general"
    public_brand_name: str = "DALEOBANKS"
    parent_identity: str = "DALEOBANKS"
    legal_principal: str = ""
    credential_ref: str = ""
    current_authorization: str = "SHADOW_ONLY"
    authorization_ref: str = ""
    posting_limits: Dict[str, Any] = field(default_factory=dict)
    risk_class: str = "tier1"
    commercial_disclosure_requirements: List[str] = field(default_factory=list)
    status: str = "SHADOW"
    created_at: datetime = field(default_factory=_utcnow)
    last_verified: Optional[datetime] = None


# ---------------------------------------------------------------------- #
# Infinite Goal Chase: aspirations, backcast paths, shared primitives
# ---------------------------------------------------------------------- #


@dataclass
class AspirationRecord:
    """One founder aspiration, kept for as long as it exists.

    A blocked aspiration is a finding, not a failure to tidy away. Nothing
    here deletes; status changes and the reason travels with it."""

    id: str = field(default_factory=_uuid)
    founder_statement: str = ""
    source_lineage: List[str] = field(default_factory=list)
    success_state: str = ""  # observable, not aspirational restatement
    importance: str = "medium"  # low | medium | high | critical
    status: str = "EXPLORATORY"
    current_evidence: List[str] = field(default_factory=list)
    missing_primitives: List[str] = field(default_factory=list)
    dependencies: List[str] = field(default_factory=list)
    legal_constraints: List[str] = field(default_factory=list)
    safety_constraints: List[str] = field(default_factory=list)
    active_backcast_id: str = ""
    current_gate: str = ""
    active_sbm: str = ""
    resource_budget: str = ""
    unlock_relationships: List[str] = field(default_factory=list)
    review_trigger: str = ""
    owner: str = ""
    status_history: List[Dict[str, Any]] = field(default_factory=list)
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)


@dataclass
class BackcastPath:
    """G, P, S for one aspiration.

    G is the observable success state. P is the minimum stage-gated path from
    that state back to today. S is the small repeatable system that weakens
    the gate standing closest to now."""

    id: str = field(default_factory=_uuid)
    aspiration_id: str = ""
    success_state: str = ""            # G
    stages: List[Dict[str, Any]] = field(default_factory=list)  # P, nearest last
    repeatable_system: str = ""        # S
    current_gate: str = ""
    superseded_by: str = ""            # revisions chain, never overwrite
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class SharedPrimitive:
    """A bottleneck that stands in front of more than one aspiration.

    Ranked by how many aspirations it unlocks, not by how interesting it is."""

    id: str = field(default_factory=_uuid)
    name: str = ""
    description: str = ""
    category: str = ""
    unlocks: List[str] = field(default_factory=list)  # aspiration ids
    disposition: str = "UNDECIDED"  # BUILD|PARTNER|FUND|OPEN_SOURCE|POPULARIZE|STANDARDIZE|PURCHASE
    disposition_rationale: str = ""
    status: str = "IDENTIFIED"  # IDENTIFIED | IN_PROGRESS | UNLOCKED | ABANDONED
    external_absorption_ref: str = ""
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class AspirationCampaign:
    """A predeclared attempt to weaken one gate.

    Every field below answers one of the six questions a campaign claiming
    aspiration progress must answer before it starts. Predeclaration is the
    point: a campaign that picks its success threshold afterwards is not
    evidence, it is a story told about whatever happened."""

    id: str = field(default_factory=_uuid)
    aspiration_id: str = ""
    gate: str = ""
    sbm: str = ""
    evidence_threshold: str = ""
    resource_ceiling: str = ""
    stop_condition: str = ""
    hypothesis: str = ""
    status: str = "PREDECLARED"  # PREDECLARED | RUNNING | STOPPED | CONCLUDED
    outcome_event_id: str = ""
    predeclared_at: datetime = field(default_factory=_utcnow)
    concluded_at: Optional[datetime] = None


@dataclass
class AspirationGateEvent:
    """What reality said about a gate.

    CLEARED is the only outcome that requires external evidence, and it is
    the only one that counts toward VERIFIED_ASPIRATION_GATES_CLEARED. A
    falsified route is a real result and is recorded as one."""

    id: str = field(default_factory=_uuid)
    aspiration_id: str = ""
    campaign_id: str = ""
    gate: str = ""
    outcome: str = "DEFERRED"  # CLEARED | REROUTED | DEFERRED | FALSIFIED
    evidence_tier: str = "aspiration"
    external_evidence_refs: List[str] = field(default_factory=list)
    narrative: str = ""
    recorded_by: str = ""
    created_at: datetime = field(default_factory=_utcnow)


# ---------------------------------------------------------------------- #
# The participant ladder: viewer -> ... -> creator of new infrastructure
# ---------------------------------------------------------------------- #


@dataclass
class ParticipantRecord:
    """One person's standing in the network, at the coarsest useful grain.

    Deliberately thin. The temptation with a record like this is to widen it
    until it becomes a psychological dossier; every field here has to earn
    its place against a stated purpose."""

    id: str = field(default_factory=_uuid)
    handle_ref: str = ""            # pseudonymous reference, never raw PII
    rung: str = "viewer"
    language: str = ""
    region: str = ""
    consent_state: str = "NONE"     # NONE | CONTACT | RESEARCH | WITHDRAWN
    consent_recorded_at: str = ""
    purposes: List[str] = field(default_factory=list)
    retention_until: str = ""
    rung_history: List[Dict[str, Any]] = field(default_factory=list)
    advancement_action_ids: List[str] = field(default_factory=list)
    contribution_notes: List[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)


@dataclass
class AdvancementAction:
    """Something a person did that left them more capable.

    Only counts when it was voluntary and verified. An unverified claim is
    kept as a claim, never promoted to the metric."""

    id: str = field(default_factory=_uuid)
    participant_id: str = ""
    action_type: str = ""
    description: str = ""
    voluntary: bool = False
    verification_method: str = ""
    verification_evidence_ref: str = ""
    verified: bool = False
    harm_reported: bool = False
    occurred_at: str = ""
    recorded_by: str = ""
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class OwnedRelationship:
    """A direct relationship that does not depend on a rented platform.

    Requires recorded consent. Migration off a social platform is offered,
    never forced and never tricked."""

    id: str = field(default_factory=_uuid)
    participant_id: str = ""
    channel: str = "email"          # email | community | app | event | newsletter
    destination_ref: str = ""
    consent_evidence_ref: str = ""
    source_surface: str = ""
    migrated_voluntarily: bool = False
    withdrawn: bool = False
    withdrawn_at: str = ""
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class CommerceRecord:
    """Money that actually moved and was reconciled.

    A row here is not created by an intent, a projection, or a test. It is
    created by a reconciled payment."""

    id: str = field(default_factory=_uuid)
    participant_id: str = ""
    offer: str = ""
    amount: float = 0.0
    currency: str = "USD"
    delivered: bool = False
    accepted: bool = False
    reconciled: bool = False
    reconciliation_ref: str = ""
    direct_cost: float = 0.0
    repeat: bool = False
    refunded: bool = False
    refund_ref: str = ""
    occurred_at: str = ""
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class CollaborationLink:
    """Two participants who found each other and built something.

    The network's value is people finding one another, so this is recorded as
    an outcome in its own right rather than as a funnel step."""

    id: str = field(default_factory=_uuid)
    participant_ids: List[str] = field(default_factory=list)
    kind: str = ""                  # research | build | mentorship | hire | partnership
    description: str = ""
    outcome: str = ""
    verified: bool = False
    verification_evidence_ref: str = ""
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class VentureHandoff:
    """A warm introduction to a venture cell such as PumpStation.

    Six things must exist before a handoff: a detected need, an eligibility
    check, a disclosure, consent, any required evidence, and a place to
    record what happened afterwards."""

    id: str = field(default_factory=_uuid)
    participant_id: str = ""
    destination: str = ""           # pumpstation | venture_cell | partner
    need_detected: str = ""
    eligibility_checked: bool = False
    eligibility_note: str = ""
    disclosure_text: str = ""
    consent_evidence_ref: str = ""
    evidence_refs: List[str] = field(default_factory=list)
    status: str = "PREPARED"        # PREPARED | SENT | ACCEPTED | DECLINED | WITHDRAWN
    outcome: str = ""
    outcome_recorded_at: str = ""
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class AudienceSegment:
    """Aggregated, lawful segment intelligence.

    Aggregate only. A segment that describes a small enough group to identify
    a person is not a segment."""

    id: str = field(default_factory=_uuid)
    name: str = ""
    language: str = ""
    region: str = ""
    population: int = 0
    attributes: Dict[str, Any] = field(default_factory=dict)
    common_problems: List[str] = field(default_factory=list)
    objections: List[str] = field(default_factory=list)
    preferred_platforms: List[str] = field(default_factory=list)
    verified_advancement_count: int = 0
    purpose: str = ""
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)


@dataclass
class TerritoryNode:
    """One stop in the knowledge and participation graph.

    Every node that makes a claim must also carry the opposing case and a way
    out. That requirement is what separates a rabbit hole that deepens what
    someone can do from one that narrows what they can believe."""

    id: str = field(default_factory=_uuid)
    title: str = ""
    surface: str = ""
    depth: int = 0
    thesis: str = ""
    counterargument: str = ""
    off_ramp: str = ""
    capability_payload: str = ""
    content_id: str = ""
    next_node_ids: List[str] = field(default_factory=list)
    terminal_action: str = ""
    created_at: datetime = field(default_factory=_utcnow)


# ---------------------------------------------------------------------- #
# Replaceable dependencies, and the debate that produces research
# ---------------------------------------------------------------------- #


@dataclass
class DependencyRecord:
    """One replaceable thing this institution leans on.

    Platform adapters, model providers, production tools, and automations are
    the same shape: an outside capability with declared bounds, a revocation
    state, and something to fall back to. Recording them as one kind is what
    makes the identity survive losing any of them."""

    id: str = field(default_factory=_uuid)
    kind: str = "platform_adapter"  # platform_adapter|model_provider|production_tool|automation
    name: str = ""
    vendor: str = ""
    version: str = ""
    role: str = ""
    status: str = "NOT_CONFIGURED"  # NOT_CONFIGURED|CONFIGURED|ACTIVE|DEGRADED|REVOKED|RETIRED
    authorized_capabilities: List[str] = field(default_factory=list)
    permitted_content_classes: List[str] = field(default_factory=list)
    posting_limit_per_day: Optional[int] = None
    rate_limit_per_hour: Optional[int] = None
    risk_class: str = "tier1"
    credential_owner: str = ""
    credential_reference: str = ""      # env:/vault:/secret-manager: only
    revocation_state: str = "NOT_REVOKED"
    evidence_requirements: List[str] = field(default_factory=list)
    rollback_mechanism: str = ""
    freeze_mechanism: str = ""
    fallback_dependency_id: str = ""
    reversible: bool = False
    observable: bool = False
    owner: str = ""
    documentation_ref: str = ""
    failure_modes: List[str] = field(default_factory=list)
    cost_note: str = ""
    latency_note: str = ""
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)


@dataclass
class DebateRecord:
    """A public argument, judged by what it produced rather than by its heat.

    A debate that generated only outrage is a weak outcome and is recorded as
    one. The strongest opposing case is required before it opens."""

    id: str = field(default_factory=_uuid)
    question: str = ""
    daleobanks_position: str = ""
    strongest_counterargument: str = ""
    evidence_class: str = "PROPOSAL"  # FACT|SUPPORTED_INFERENCE|PROPOSAL|EXPERIMENT|ASPIRATION|SPECULATION
    content_ids: List[str] = field(default_factory=list)
    outcomes: List[str] = field(default_factory=list)
    outcome_refs: Dict[str, Any] = field(default_factory=dict)
    productive: bool = False
    closed_at: str = ""
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class ResearchLead:
    """An unresolved technical question with somewhere to send it.

    Public discussion is not scientific closure, so a lead carries its
    verification state explicitly and starts unverified."""

    id: str = field(default_factory=_uuid)
    debate_id: str = ""
    question: str = ""
    primitive_id: str = ""
    experts_identified: List[str] = field(default_factory=list)
    hypothesis: str = ""
    partner_ref: str = ""
    disposition: str = "UNDECIDED"  # BUILD|PARTNER|FUND|OPEN_SOURCE|POPULARIZE|STANDARDIZE|PURCHASE
    status: str = "OPEN"  # OPEN|IN_PROGRESS|RESOLVED|FALSIFIED|ABANDONED
    result: str = ""
    independently_verified: bool = False
    verification_ref: str = ""
    absorbed_capability_ref: str = ""
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class IncidentRecord:
    """Something went wrong, what the system did about it, and how it got back.

    A freeze that leaves no trace cannot be audited, cannot be lifted
    deliberately, and quietly becomes permanent or quietly evaporates. Both
    failures are worse than the incident."""

    id: str = field(default_factory=_uuid)
    kind: str = ""  # security|reputational|legal|platform|data|budget|scheduler|other
    severity: str = "low"  # low | medium | high | critical
    summary: str = ""
    detected_by: str = ""
    detected_at: str = ""
    posture: str = "RUN"  # RUN|PAUSE|DRAFT_ONLY|READ_ONLY|SILENT
    posture_reason: str = ""
    evidence_refs: List[str] = field(default_factory=list)
    affected_dependency_ids: List[str] = field(default_factory=list)
    affected_account_ids: List[str] = field(default_factory=list)
    escalated_to: str = ""
    status: str = "OPEN"  # OPEN | CONTAINED | RECOVERED | CLOSED_UNRESOLVED
    recovery_conditions: List[str] = field(default_factory=list)
    recovery_evidence_refs: List[str] = field(default_factory=list)
    recovered_at: str = ""
    posture_history: List[Dict[str, Any]] = field(default_factory=list)
    learning: str = ""
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class ExperimentProposal:
    """A proposed widening of the bandit's action space (new arm values,
    routing weights, intensity range), pending human review. Nothing the
    planner proposes here reaches the optimizer until it is approved."""

    id: str = field(default_factory=_uuid)
    dimension: str = ""  # post_type | topic | cta_variant | intensity | platform_weight
    value: str = ""
    rationale: str = ""
    evidence: Dict[str, Any] = field(default_factory=dict)
    status: str = "pending"  # pending | approved | rejected
    created_at: datetime = field(default_factory=_utcnow)
    decided_at: Optional[datetime] = None
    actor: Optional[str] = None


@dataclass
class PersonaVersion:
    """Persona version history with audit trail."""

    version: int
    hash: str
    actor: Optional[str]
    payload: Dict[str, Any]
    created_at: datetime = field(default_factory=_utcnow)



@dataclass
class ComponentRecord:
    """One piece of the larger work, and the deadline on its proof."""

    id: str = field(default_factory=_uuid)
    name: str = ""
    tier: str = "action"
    dimensions: List[str] = field(default_factory=list)
    expected_external_consequence: str = ""
    proof_deadline: Optional[datetime] = None
    state: str = "PROVISIONAL"
    maturity: str = "BLUEPRINT"
    hardening_evidence: List[str] = field(default_factory=list)
    survived_failure_modes: List[str] = field(default_factory=list)
    parent_id: Optional[str] = None
    admitted_proof_count: int = 0
    rejected_proof_count: int = 0
    best_evidence_tier: Optional[str] = None
    harvested: bool = False
    verdict: Optional[str] = None
    verdict_reason: Optional[str] = None
    created_at: datetime = field(default_factory=_utcnow)
    resolved_at: Optional[datetime] = None


@dataclass
class ProofRecord:
    """A claim that a component caused something outside this system."""

    id: str = field(default_factory=_uuid)
    component_id: str = ""
    evidence_tier: str = "aspiration"
    external_reference: str = ""
    description: str = ""
    admitted: bool = False
    rejection_reason: Optional[str] = None
    recorded_at: datetime = field(default_factory=_utcnow)


@dataclass
class HarvestRecord:
    """What was learned, extracted before the thing that taught it is removed."""

    id: str = field(default_factory=_uuid)
    component_id: str = ""
    lesson: str = ""
    transferable_to: List[str] = field(default_factory=list)
    cost_paid: str = ""
    recorded_at: datetime = field(default_factory=_utcnow)

@dataclass
class CorrectionRecord:
    """A claim that was wrong, what is right, and whether people were told."""

    id: str = field(default_factory=_uuid)
    claim_id: str = ""
    original_statement: str = ""
    corrected_statement: str = ""
    reason: str = ""
    evidence_ref: str = ""
    material: bool = True
    affected_content_ids: List[str] = field(default_factory=list)
    affected_receipt_ids: List[str] = field(default_factory=list)
    status: str = "ISSUED"          # ISSUED | PUBLISHED | ACKNOWLEDGED
    published_ref: str = ""
    published_at: str = ""
    acknowledged_ref: str = ""
    created_at: datetime = field(default_factory=_utcnow)


@dataclass
class CohortRecord:
    """People moving along one learning path together."""

    id: str = field(default_factory=_uuid)
    name: str = ""
    purpose: str = ""
    node_ids: List[str] = field(default_factory=list)
    # participant_id -> completed steps, each backed by one verified action
    progress: Dict[str, List[Dict[str, str]]] = field(default_factory=dict)
    created_at: datetime = field(default_factory=_utcnow)


__all__ = [
    "CorrectionRecord",
    "CohortRecord",
    "Tweet",
    "Action",
    "KPI",
    "PilotAcceptance",
    "ArtifactFork",
    "CoalitionPartner",
    "Citation",
    "HelpfulnessFeedback",
    "Note",
    "FollowersSnapshot",
    "Redirect",
    "ArmsLog",
    "SensedEvent",
    "Relationship",
    "Conversion",
    "DiscoveryProposal",
    "GoalProposal",
    "ApprovalRequest",
    "CapabilityGrant",
    "SelfSignal",
    "ContextPacket",
    "Idea",
    "OpportunityPacket",
    "VentureAssessment",
    "ValidationResult",
    "MediaAssetDraft",
    "SourceRecord",
    "ClaimRecord",
    "ContentRecord",
    "LocalizedArtifact",
    "PublicationReceipt",
    "ContentExperiment",
    "AccountLane",
    "AspirationRecord",
    "BackcastPath",
    "SharedPrimitive",
    "AspirationCampaign",
    "AspirationGateEvent",
    "ParticipantRecord",
    "AdvancementAction",
    "OwnedRelationship",
    "CommerceRecord",
    "CollaborationLink",
    "VentureHandoff",
    "AudienceSegment",
    "TerritoryNode",
    "DependencyRecord",
    "DebateRecord",
    "ResearchLead",
    "IncidentRecord",
    "ExperimentProposal",
    "PersonaVersion",
    "ComponentRecord",
    "ProofRecord",
    "HarvestRecord",
]
