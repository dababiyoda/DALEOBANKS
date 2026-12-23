"""
Background job scheduler for DaLeoBanks AI Agent
Orchestrates 24/7 autonomous operation
"""

import asyncio
import random
from datetime import datetime, timedelta, UTC
from typing import Dict, Any, Optional, List
import traceback

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from config import get_config, subscribe_to_updates
from db.session import get_db_session, init_db
from db.models import Action, DiscoveryProposal, Relationship, Tweet
from services.multiplexer import SocialMultiplexer
from services.x_client import XClient
from services.llm_adapter import LLMAdapter
from services.generator import Generator
from services.selector import Selector
from services.analytics import AnalyticsService
from services.kpi import KPIService
from services.planner import PlannerService
from services.persona_store import PersonaStore
from services.self_model import SelfModelService
from services.optimizer import Optimizer
from services.reflection import ReflectionService
from services.logging_utils import get_logger
from services.crisis import CrisisService
from services.memory import MemoryService
from services.perception import PerceptionService
from services.consolidation import ConsolidationService
from services.constitution import ConstitutionGuard
from services.critic import Critic
from services.ethics_guard import EthicsGuard
from services.heartbeat import Heartbeat
from services.ledger import get_kill_switch, get_ledger
from services.simulator import ReceptionPredictor
from services.thought_dsl import ThoughtPlan, ThoughtInterpreter
from services.world_model import get_world_model
from services.instinct import (
    ALLOW, BLOCK, DM_INSTEAD, HUMAN_REVIEW, NEEDS_HUMAN, PROCEED_VERDICTS,
    REWRITE, InstinctEngine, IdentityGate,
)
from services.operator_line import get_operator_line
from services import context_packet
from services.digest import DigestService

logger = get_logger(__name__)

# Global scheduler
scheduler: Optional[AsyncIOScheduler] = None
start_time = datetime.now(UTC)

# Services
config = get_config()
persona_store = PersonaStore()
x_client = XClient()
perception_service = PerceptionService()
multiplexer = SocialMultiplexer(config=config, x_client=x_client)
llm_adapter = LLMAdapter()
generator = Generator(persona_store, llm_adapter)
selector = Selector(
    persona_store,
    perception_service=perception_service,
)
analytics_service = AnalyticsService()
kpi_service = KPIService()
reflection_service = ReflectionService()
planner_service = PlannerService()
self_model_service = SelfModelService(persona_store)
optimizer = Optimizer()
crisis_service = CrisisService()
memory_service = MemoryService()
ethics_guard = EthicsGuard()
thought_interpreter = ThoughtInterpreter(
    ethics_guard, critic=Critic(), ledger=get_ledger()
)
heartbeat = Heartbeat(get_kill_switch(), get_ledger())
constitution_guard = ConstitutionGuard(ledger=get_ledger(), kill_switch=get_kill_switch())
consolidation_service = ConsolidationService(llm_adapter, ledger=get_ledger())
reception_predictor = ReceptionPredictor()
instinct_engine = InstinctEngine(persona_store)
identity_gate = IdentityGate(persona_store)
operator_line = get_operator_line()
digest_service = DigestService(ledger=get_ledger())

# Track pagination cursors for perception ingest to avoid refetching.
_perception_state: Dict[str, Any] = {}


def _on_config_update(cfg, changes: Dict[str, Any]) -> None:
    if "LIVE" in changes:
        logger.info("Runner observed LIVE toggle -> %s", "on" if cfg.LIVE else "off")


_unsubscribe = subscribe_to_updates(_on_config_update)

async def start_scheduler():
    """Start the background scheduler"""
    global scheduler
    
    if scheduler and scheduler.running:
        return
    
    scheduler = AsyncIOScheduler()
    
    # Add jobs with random jitter
    await _add_jobs()
    
    scheduler.start()
    logger.info("Background scheduler started")

async def stop_scheduler():
    """Stop the background scheduler"""
    global scheduler
    
    if scheduler and scheduler.running:
        scheduler.shutdown()
        logger.info("Background scheduler stopped")

async def _add_jobs():
    """Add all scheduled jobs"""
    
    # Proposal posting job
    scheduler.add_job(
        heartbeat.supervise('post_proposal', post_proposal_job),
        IntervalTrigger(
            minutes=random.randint(*config.POST_TWEET_EVERY),
            jitter=300  # 5 minute jitter
        ),
        id='post_proposal',
        max_instances=1
    )
    
    # Reply to mentions job
    scheduler.add_job(
        heartbeat.supervise('reply_mentions', reply_mentions_job),
        IntervalTrigger(
            minutes=random.randint(*config.REPLY_MENTIONS_EVERY),
            jitter=120  # 2 minute jitter
        ),
        id='reply_mentions',
        max_instances=1
    )
    
    # Search and engage job
    scheduler.add_job(
        heartbeat.supervise('search_engage', search_and_engage_job),
        IntervalTrigger(
            minutes=random.randint(*config.SEARCH_ENGAGE_EVERY),
            jitter=180  # 3 minute jitter
        ),
        id='search_engage',
        max_instances=1
    )

    # Thread publishing job
    scheduler.add_job(
        heartbeat.supervise('post_thread', publish_thread_job),
        IntervalTrigger(
            minutes=random.randint(240, 360),
            jitter=420
        ),
        id='post_thread',
        max_instances=1
    )

    # Value-first DM job
    scheduler.add_job(
        heartbeat.supervise('value_dm', value_dm_job),
        IntervalTrigger(
            minutes=random.randint(180, 300),
            jitter=360
        ),
        id='value_dm',
        max_instances=1
    )

    # Perception ingest job
    scheduler.add_job(
        heartbeat.supervise('perception_ingest', perception_job),
        IntervalTrigger(minutes=15, jitter=60),
        id='perception_ingest',
        max_instances=1
    )

    # Inbound DM ingest job (hearing, not speaking - read-only)
    scheduler.add_job(
        heartbeat.supervise('dm_ingest', dm_ingest_job),
        IntervalTrigger(minutes=15, jitter=90),
        id='dm_ingest',
        max_instances=1
    )

    # Crisis monitoring job
    scheduler.add_job(
        heartbeat.supervise('crisis_watch', crisis_watch_job),
        IntervalTrigger(minutes=5, jitter=30),
        id='crisis_watch',
        max_instances=1
    )
    
    # Analytics pull job
    scheduler.add_job(
        heartbeat.supervise('analytics_pull', analytics_pull_job),
        IntervalTrigger(
            minutes=random.randint(*config.ANALYTICS_PULL_EVERY),
            jitter=300
        ),
        id='analytics_pull',
        max_instances=1
    )
    
    # KPI rollup job
    scheduler.add_job(
        heartbeat.supervise('kpi_rollup', kpi_rollup_job),
        IntervalTrigger(
            minutes=random.randint(*config.KPI_ROLLUP_EVERY),
            jitter=600
        ),
        id='kpi_rollup',
        max_instances=1
    )
    
    # Daily follower snapshot
    scheduler.add_job(
        heartbeat.supervise('follower_snapshot', follower_snapshot_job),
        CronTrigger(hour=config.FOLLOWER_SNAPSHOT_DAILY_HOUR),
        id='follower_snapshot',
        max_instances=1
    )
    
    # Nightly reflection
    scheduler.add_job(
        heartbeat.supervise('nightly_reflection', nightly_reflection_job),
        CronTrigger(hour=config.NIGHTLY_REFLECTION_HOUR),
        id='nightly_reflection',
        max_instances=1
    )

    # Daily discovery: propose new voices/keywords for human review
    scheduler.add_job(
        heartbeat.supervise('discovery', discovery_job),
        CronTrigger(hour=6),
        id='discovery',
        max_instances=1
    )

    # Dream consolidation: merge near-duplicate lessons while idle
    scheduler.add_job(
        heartbeat.supervise('dream_consolidation', dream_consolidation_job),
        CronTrigger(hour=5),
        id='dream_consolidation',
        max_instances=1
    )
    
    # Weekly planning
    scheduler.add_job(
        heartbeat.supervise('weekly_planning', weekly_planning_job),
        CronTrigger(day_of_week='sun', hour=5),  # Sunday at 5 AM
        id='weekly_planning',
        max_instances=1
    )

async def _gate_draft(content: str, kind: str, context: Dict[str, Any], regenerate=None) -> Optional[str]:
    """Run a draft through the Identity Gate. ``rewrite`` gets one
    regeneration attempt; ``needs_human`` files an operator approval request;
    ``block`` (or a failed rewrite) drops the draft. Returns the publishable
    content or None."""
    review = identity_gate.review(content, kind, context)
    if review["outcome"] == REWRITE and regenerate is not None:
        retry = await regenerate()
        if retry and "error" not in retry:
            content = retry["content"]
            review = identity_gate.review(content, kind, context)
    if review["outcome"] == ALLOW:
        return content
    if review["outcome"] == NEEDS_HUMAN:
        try:
            with get_db_session() as session:
                operator_line.request_approval(
                    session,
                    kind="publish",
                    summary=f"{kind} draft on '{context.get('topic', '')}' needs your call",
                    payload={"content": content, "kind": kind, "topic": context.get("topic")},
                    rationale=review["reason"],
                )
        except Exception as exc:
            logger.error(f"Failed to file approval request: {exc}")
        logger.info("Draft escalated to operator: %s", review["reason"])
        return None
    logger.info("Identity gate stopped %s draft: %s", kind, review["reason"])
    return None


async def post_proposal_job():
    """Generate and post a proposal tweet"""
    try:
        if not crisis_service.guard(action="post_proposal"):
            return

        # Get next action from selector
        action = await selector.decide_next_action()

        if action.get("type") != "POST_PROPOSAL":
            logger.info("Selector chose different action, skipping proposal")
            return

        topic = action.get("topic", "general")
        intensity = action.get("intensity", config.MIN_INTENSITY_LEVEL)

        # Instinct reflex: is this opportunity worth the identity's time?
        instinct = instinct_engine.assess({"kind": "proposal", "topic": topic})
        if instinct["verdict"] == HUMAN_REVIEW:
            with get_db_session() as session:
                operator_line.request_approval(
                    session,
                    kind="instinct",
                    summary=f"Proposal slot on '{topic}' flagged for review",
                    payload={"topic": topic},
                    rationale=instinct["reason"],
                    priority="P1",
                )
            return
        if instinct["verdict"] not in PROCEED_VERDICTS:
            logger.info(
                "Instinct %s on proposal topic '%s': %s",
                instinct["verdict"], topic, instinct["reason"],
            )
            return

        result = await generator.make_proposal(topic, intensity)

        if "error" in result:
            logger.error(f"Proposal generation failed: {result['error']}")
            return

        # Identity gate: does this draft sound like us and serve the mission?
        content = await _gate_draft(
            result["content"], "proposal", {"topic": topic},
            regenerate=lambda: generator.make_proposal(topic, intensity),
        )
        if content is None:
            return
        result["content"] = content

        # Run the outbound content through the inspectable reasoning gate:
        # the plan (and the exact gate decision) lands in the decision ledger
        # before anything is published.
        plan = ThoughtPlan(goal=f"post proposal on {topic}")
        plan.add_action(result["content"])
        verdict = thought_interpreter.run(plan)
        if not verdict["completed"]:
            logger.warning(
                "Proposal blocked by thought gate: %s", verdict.get("reasons")
            )
            return

        # Internal simulator (advisory): predict reception from history and
        # ledger it next to the publish so predicted-vs-actual is auditable.
        prediction: Dict[str, Any] = {}
        try:
            with get_db_session() as session:
                prediction = reception_predictor.predict(
                    session, topic=topic, hour=action.get("hour_bin"),
                )
            get_ledger().record("reception_prediction", {
                "topic": topic,
                "hour": action.get("hour_bin"),
                **prediction,
            })
        except Exception as exc:
            logger.error(f"Reception prediction failed: {exc}")

        publish_result = await multiplexer.publish(
            result["content"],
            kind="post",
            intensity=intensity,
            metadata={"topic": topic},
        )

        x_result = publish_result.get("x")

        if x_result and not x_result.dry_run:
            # Store in database
            with get_db_session() as session:
                from db.models import Tweet

                tweet = Tweet(
                    id=x_result.post_id,
                    text=result["content"],
                    kind="proposal",
                    topic=topic,
                    hour_bin=action.get("hour_bin"),
                    cta_variant=action.get("cta_variant"),
                    intensity=action.get("intensity"),
                    predicted_j=prediction.get("predicted_j"),
                )
                session.add(tweet)
                session.commit()

                arm_metadata = action.get("arm_metadata") or {}
                optimizer.experiments.log_arm_selection(
                    session,
                    tweet_id=x_result.post_id,
                    post_type=arm_metadata.get("post_type", "proposal"),
                    topic=topic,
                    hour_bin=action.get("hour_bin", datetime.now().hour),
                    cta_variant=action.get("cta_variant", "learn_more"),
                    intensity=action.get("intensity"),
                    sampled_prob=arm_metadata.get("sampled_prob", 0.5),
                )

            # Log action
            meta = {
                "tweet_id": x_result.post_id,
                "topic": topic,
                "character_count": len(result["content"]),
            }
            signals = analytics_service.derive_structured_outcome_from_text(
                content=result["content"],
                context={"topic": topic, "channel": "x"},
            )
            _merge_signal_meta(meta, signals)

            await _log_action("proposal_posted", meta)

            logger.info(f"Posted proposal: {x_result.post_id}")
        else:
            logger.info("DRY RUN - Proposal would be posted", extra={"topic": topic})

    except Exception as e:
        logger.error(f"Proposal job failed: {e}")
        traceback.print_exc()

async def reply_mentions_job():
    """Reply to recent mentions"""
    try:
        if not config.LIVE or not x_client:
            logger.info("X client not available")
            return

        if not crisis_service.guard(action="reply_mentions"):
            return

        action = await selector.decide_next_action()
        if action.get("type") != "REPLY_MENTIONS":
            logger.info("Selector chose different action, skipping replies")
            return

        # Get recent mentions
        mentions = await x_client.get_mentions()
        
        if not mentions:
            logger.info("No new mentions to reply to")
            return
        
        # Process up to 3 mentions
        max_mentions = action.get("max_mentions", 3)

        for mention in mentions[:max_mentions]:
            try:
                # Generate reply
                arm_metadata = action.get("arm_metadata") or {}
                topic = action.get("topic") or arm_metadata.get("topic") or mention.get("username") or "reply"
                hour_bin = action.get("hour_bin")
                if hour_bin is None:
                    hour_bin = arm_metadata.get("hour_bin")
                if hour_bin is None:
                    hour_bin = datetime.now().hour

                try:
                    normalized_hour_bin = int(hour_bin)
                except (TypeError, ValueError):
                    normalized_hour_bin = hour_bin

                cta_variant = action.get("cta_variant") or arm_metadata.get("cta_variant") or "reply_default"

                # Distill the mention into a structured packet: sanitized
                # text, claims, stakes, and injection risk. Raw text is
                # preserved in the vault; only the sanitized form travels.
                packet = context_packet.from_mention(mention, topic=topic)

                context = {
                    "original_tweet": packet.text,
                    "author_info": {"username": mention.get("username", "unknown")},
                    "topic": topic
                }

                # Social memory: replies acknowledge shared history.
                with get_db_session() as session:
                    rel = memory_service.get_relationship(
                        session,
                        mention.get("author_id") or mention.get("username", ""),
                    )
                if rel:
                    context["relationship"] = {
                        "handle": rel.handle,
                        "interactions": rel.interaction_count,
                        "sentiment": rel.sentiment_score,
                        "topics": list(rel.topics),
                    }

                # Instinct reflex on the inbound mention before spending a reply.
                instinct = instinct_engine.assess(context_packet.as_opportunity(
                    packet, kind="mention", relationship=context.get("relationship"),
                ))
                if instinct["verdict"] == HUMAN_REVIEW:
                    with get_db_session() as session:
                        operator_line.request_approval(
                            session,
                            kind="instinct",
                            summary=f"Mention from @{mention.get('username', '?')} flagged for review",
                            payload={"mention_id": mention["id"], "topic": topic},
                            rationale=instinct["reason"],
                            priority="P1",
                        )
                    continue
                if instinct["verdict"] == DM_INSTEAD:
                    logger.info(
                        "Instinct: de-escalate @%s privately (value_dm owns that), skipping public reply",
                        mention.get("username", "?"),
                    )
                    continue
                if instinct["verdict"] not in PROCEED_VERDICTS:
                    logger.info(
                        "Instinct %s on mention from @%s: %s",
                        instinct["verdict"], mention.get("username", "?"), instinct["reason"],
                    )
                    continue

                intensity = action.get("intensity", config.MIN_INTENSITY_LEVEL)
                result = await generator.make_reply(context, intensity)

                if "error" in result:
                    logger.warning(f"Reply generation failed: {result['error']}")
                    continue

                # Identity gate on the drafted reply.
                gated = await _gate_draft(
                    result["content"], "reply",
                    {"topic": topic, "author": mention.get("username")},
                    regenerate=lambda: generator.make_reply(context, intensity),
                )
                if gated is None:
                    continue
                result["content"] = gated

                publish_result = await multiplexer.publish(
                    result["content"],
                    kind="reply",
                    in_reply_to=mention["id"],
                    intensity=intensity,
                )

                reply_result = publish_result.get("x")

                if reply_result and not reply_result.dry_run:
                    # Store in database
                    with get_db_session() as session:
                        from db.models import Tweet
                        tweet = Tweet(
                            id=reply_result.post_id,
                            text=result["content"],
                            kind="reply",
                            ref_tweet_id=mention["id"],
                            topic=topic,
                            hour_bin=normalized_hour_bin,
                            cta_variant=cta_variant,
                            intensity=intensity,
                        )
                        session.add(tweet)
                        session.commit()

                        arm_hour_raw = arm_metadata.get("hour_bin", normalized_hour_bin)
                        try:
                            arm_hour_bin = int(arm_hour_raw)
                        except (TypeError, ValueError):
                            if isinstance(normalized_hour_bin, int):
                                arm_hour_bin = normalized_hour_bin
                            else:
                                arm_hour_bin = datetime.now().hour

                        optimizer.experiments.log_arm_selection(
                            session,
                            tweet_id=reply_result.post_id,
                            post_type=(arm_metadata.get("post_type") or "reply"),
                            topic=arm_metadata.get("topic", topic),
                            hour_bin=arm_hour_bin,
                            cta_variant=arm_metadata.get("cta_variant", cta_variant),
                            intensity=arm_metadata.get("intensity", intensity),
                            sampled_prob=arm_metadata.get("sampled_prob", 0.5),
                        )

                        # Social memory: remember who we talked to and how it felt.
                        memory_service.record_interaction(
                            session,
                            user_id=mention.get("author_id") or mention.get("username", "unknown"),
                            handle=mention.get("username"),
                            kind="mention",
                            topic=topic,
                            text=mention.get("text"),
                        )

                    meta = {
                        "reply_id": reply_result.post_id,
                        "original_id": mention["id"],
                    }
                    reply_signals = analytics_service.derive_structured_outcome_from_text(
                        content=result["content"],
                        context={"topic": mention.get("username", "reply"), "channel": "x"},
                    )
                    mention_feedback = analytics_service.derive_structured_outcome_from_text(
                        content=mention.get("text", ""),
                        context={"topic": mention.get("id"), "channel": "x_mentions"},
                    )
                    _merge_signal_meta(meta, reply_signals)
                    _merge_signal_meta(meta, mention_feedback)

                    await _log_action("mention_replied", meta)

                    logger.info(f"Replied to mention: {reply_result.post_id}")
                else:
                    logger.info(f"DRY RUN - Would reply: {result['content'][:100]}...")

            except Exception as e:
                logger.error(f"Failed to reply to mention {mention['id']}: {e}")
        
    except Exception as e:
        logger.error(f"Reply mentions job failed: {e}")

async def search_and_engage_job():
    """Search for relevant content and engage"""
    try:
        if not config.LIVE or not x_client:
            logger.info("X client not available")
            return

        if not crisis_service.guard(action="search_engage"):
            return

        action = await selector.decide_next_action()
        if action.get("type") != "SEARCH_ENGAGE":
            logger.info("Selector chose different action, skipping search")
            return

        search_terms = action.get("search_terms", ["mechanisms", "coordination"])
        intensity = action.get("intensity", config.MIN_INTENSITY_LEVEL)

        for term in search_terms:
            try:
                tweets = await x_client.search_recent(f"{term} -is:retweet", max_results=5)

                for tweet in tweets:
                    relevance = _calculate_relevance(tweet["text"], term)

                    if relevance >= 4:
                        # Record an engagement only if it happened: a refused
                        # (ungranted) live write returns False.
                        if (config.ENABLE_LIKES and random.random() < 0.8
                                and await x_client.like(tweet["id"])):
                            like_meta = {"tweet_id": tweet["id"], "term": term}
                            like_signals = analytics_service.derive_structured_outcome_from_text(
                                content=tweet.get("text", ""),
                                context={"topic": term, "channel": "x_search"},
                            )
                            _merge_signal_meta(like_meta, like_signals)
                            await _log_action("tweet_liked", like_meta)

                        if (config.ENABLE_REPOSTS and random.random() < 0.3
                                and await x_client.repost(tweet["id"])):
                            repost_meta = {"tweet_id": tweet["id"], "term": term}
                            repost_signals = analytics_service.derive_structured_outcome_from_text(
                                content=tweet.get("text", ""),
                                context={"topic": term, "channel": "x_search"},
                            )
                            _merge_signal_meta(repost_meta, repost_signals)
                            await _log_action("tweet_retweeted", repost_meta)

                        if config.ENABLE_QUOTES and random.random() < 0.2:
                            context = {"original_tweet": tweet["text"], "topic": term}
                            result = await generator.make_quote(context, intensity)

                            if "error" not in result:
                                publish_result = await multiplexer.publish(
                                    result["content"],
                                    kind="quote",
                                    quote_to=tweet["id"],
                                    intensity=intensity,
                                )
                                quote_result = publish_result.get("x")
                                if quote_result and not quote_result.dry_run:
                                    meta = {
                                        "quote_id": quote_result.post_id,
                                        "original_id": tweet["id"],
                                    }
                                    quote_signals = analytics_service.derive_structured_outcome_from_text(
                                        content=result["content"],
                                        context={"topic": term, "channel": "x"},
                                    )
                                    source_signals = analytics_service.derive_structured_outcome_from_text(
                                        content=tweet.get("text", ""),
                                        context={"topic": term, "channel": "x_search"},
                                    )
                                    _merge_signal_meta(meta, quote_signals)
                                    _merge_signal_meta(meta, source_signals)

                                    await _log_action("quote_tweeted", meta)

            except Exception as e:
                logger.error(f"Search engagement failed for term '{term}': {e}")

    except Exception as e:
        logger.error(f"Search and engage job failed: {e}")


async def publish_thread_job():
    """Generate and publish a persona-aligned thread."""

    try:
        if not crisis_service.guard(action="post_thread"):
            return

        action = await selector.decide_next_action()
        if action.get("type") != "POST_THREAD":
            logger.info("Selector chose different action, skipping thread")
            return

        topic = action.get("topic", "general")
        intensity = action.get("intensity", config.MIN_INTENSITY_LEVEL + 1)
        arm_metadata = action.get("arm_metadata") or {}

        hour_bin = action.get("hour_bin")
        if hour_bin is None:
            hour_bin = arm_metadata.get("hour_bin")
        if hour_bin is None:
            hour_bin = datetime.now().hour

        try:
            normalized_hour_bin = int(hour_bin)
        except (TypeError, ValueError):
            normalized_hour_bin = hour_bin

        cta_variant = action.get("cta_variant") or arm_metadata.get("cta_variant") or "thread_default"
        thread_plan = await generator.make_thread(topic=topic, intensity=intensity)

        if "error" in thread_plan:
            logger.error("Thread generation failed: %s", thread_plan["error"])
            return

        posts = thread_plan.get("posts", [])
        if not posts:
            logger.info("Thread generation returned no posts")
            return

        previous_tweet_id: Optional[str] = None
        posted_ids: List[str] = []

        for index, post in enumerate(posts):
            metadata = {
                "topic": topic,
                "thread_index": index,
            }
            metadata["hour_bin"] = normalized_hour_bin
            media_payload = post.get("media")
            if media_payload:
                metadata["media"] = media_payload

            publish_result = await multiplexer.publish(
                post.get("content", ""),
                kind="thread",
                intensity=intensity,
                in_reply_to=previous_tweet_id,
                metadata=metadata,
            )

            x_result = publish_result.get("x")
            if not x_result:
                logger.info("No X result returned for thread segment %d", index)
                previous_tweet_id = None
                continue

            previous_tweet_id = x_result.post_id
            posted_ids.append(x_result.post_id)

            if x_result.dry_run:
                logger.info(
                    "DRY RUN - Would publish thread segment %d: %s",
                    index + 1,
                    post.get("content", "")[:120],
                )
                continue

            with get_db_session() as session:
                tweet_record = Tweet(
                    id=x_result.post_id,
                    text=post.get("content", ""),
                    kind="thread_root" if index == 0 else "thread_segment",
                    topic=topic,
                    ref_tweet_id=posted_ids[index - 1] if index > 0 else None,
                    intensity=intensity,
                    hour_bin=normalized_hour_bin,
                    cta_variant=cta_variant,
                )
                session.add(tweet_record)
                session.commit()

                if index == 0:
                    arm_hour_raw = arm_metadata.get("hour_bin", normalized_hour_bin)
                    try:
                        arm_hour_bin = int(arm_hour_raw)
                    except (TypeError, ValueError):
                        if isinstance(normalized_hour_bin, int):
                            arm_hour_bin = normalized_hour_bin
                        else:
                            arm_hour_bin = datetime.now().hour

                    optimizer.experiments.log_arm_selection(
                        session,
                        tweet_id=x_result.post_id,
                        post_type=arm_metadata.get("post_type", "thread"),
                        topic=arm_metadata.get("topic", topic),
                        hour_bin=arm_hour_bin,
                        cta_variant=arm_metadata.get("cta_variant", cta_variant),
                        intensity=arm_metadata.get("intensity", intensity),
                        sampled_prob=arm_metadata.get("sampled_prob", 0.5),
                    )

            segment_meta = {
                "tweet_id": x_result.post_id,
                "thread_index": index,
                "topic": topic,
                "character_count": len(post.get("content", "")),
            }
            await _log_action("thread_segment_posted", segment_meta)

        if posted_ids:
            summary_meta = {
                "thread_root": posted_ids[0],
                "segment_count": len(posted_ids),
                "topic": topic,
                "intensity": intensity,
            }
            if thread_plan.get("dm_copy"):
                summary_meta["dm_preview"] = thread_plan["dm_copy"][:140]
            await _log_action("thread_published", summary_meta)

        if thread_plan.get("dm_copy"):
            logger.info("Thread DM copy prepared for follow-up outreach")

    except Exception as exc:
        logger.error("Thread job failed: %s", exc)


async def dm_ingest_job():
    """Read incoming DMs so the agent can hear replies in private.

    Inbound text is untrusted input: it is screened by the EthicsGuard
    before it can influence anything, stored in the durable store, and
    only metadata (never private message text) goes to the ledger.
    """
    try:
        if not config.ENABLE_DMS or not x_client or not x_client.is_healthy():
            return

        payload = await x_client.get_dm_events()
        events = payload.get("events") or []
        if not events:
            return

        ledger = get_ledger()
        new_count = 0
        with get_db_session() as session:
            seen_ids = {
                action.meta_json.get("dm_event_id")
                for action in session.query(Action)
                .filter(lambda a: a.kind in ("dm_received", "dm_flagged"))
                .all()
                if action.meta_json
            }

            for event in events:
                event_id = event.get("id")
                sender_id = event.get("sender_id") or ""
                text = event.get("text") or ""
                if not event_id or event_id in seen_ids:
                    continue
                # Skip our own outbound messages in the event stream.
                if x_client.self_id and sender_id == x_client.self_id:
                    continue

                # Distill through the firewall: raw text is vaulted for
                # audit; only sanitized text is stored/used; instruction-
                # shaped content is quarantined like a harmful message.
                packet = context_packet.from_dm(event)
                verdict = ethics_guard.validate_text(packet.text)
                flag_reasons = [] if verdict.approved else list(verdict.reasons)
                if packet.risk >= 0.4:
                    flag_reasons.append("injection_suspect")
                kind = "dm_received" if not flag_reasons else "dm_flagged"
                session.add(Action(kind=kind, meta_json={
                    "dm_event_id": event_id,
                    "sender_id": sender_id,
                    "text": packet.text,
                    "vault_id": packet.provenance.get("vault_id"),
                    "created_at": event.get("created_at"),
                    "flag_reasons": flag_reasons,
                }))
                ledger.record("dm_received", {
                    "event_id": event_id,
                    "sender_id": sender_id,
                    "flagged": bool(flag_reasons),
                    "injection_risk": packet.risk,
                })
                memory_service.record_interaction(
                    session,
                    user_id=sender_id or "unknown",
                    kind="dm",
                    text=packet.text if not flag_reasons else None,
                )
                new_count += 1
            session.commit()

        if new_count:
            logger.info(f"Ingested {new_count} inbound DM events")

    except Exception as e:
        logger.error(f"DM ingest job failed: {e}")


def _find_unanswered_dm(session) -> Optional[Dict[str, Any]]:
    """Most recent clean inbound DM whose sender we haven't answered since."""
    received = (
        session.query(Action)
        .filter(lambda a: a.kind == "dm_received")
        .order_by(lambda a: a.created_at, descending=True)
        .all()
    )
    if not received:
        return None
    answered = {
        (a.meta_json or {}).get("reply_to_event_id")
        for a in session.query(Action)
        .filter(lambda a: a.kind in ("value_dm_sent", "value_dm_drafted"))
        .all()
    }
    for action in received:
        meta = action.meta_json or {}
        if meta.get("dm_event_id") and meta["dm_event_id"] not in answered and meta.get("sender_id"):
            return meta
    return None


async def value_dm_job():
    """Send a value-first DM: reply to unanswered inbound DMs first."""

    try:
        if not config.ENABLE_DMS:
            logger.info("DM capability disabled; skipping value DM job")
            return

        if not crisis_service.guard(action="send_value_dm"):
            return

        # Hearing before speaking: an unanswered inbound DM outranks
        # cold outreach chosen by the selector.
        inbound = None
        with get_db_session() as session:
            inbound = _find_unanswered_dm(session)

        if inbound:
            action = {
                "type": "SEND_VALUE_DM",
                "recipient": {"id": inbound["sender_id"], "topics": []},
                "intensity": config.MIN_INTENSITY_LEVEL,
                "seed": (
                    "Reply helpfully and concretely to this message we received: "
                    f"{inbound.get('text', '')[:280]}"
                ),
                "reply_to_event_id": inbound.get("dm_event_id"),
            }
        else:
            action = await selector.decide_next_action()
            if action.get("type") != "SEND_VALUE_DM":
                logger.info("Selector chose different action, skipping value DM")
                return

        recipient = action.get("recipient") or {}
        recipient_id = str(
            recipient.get("id")
            or recipient.get("user_id")
            or recipient.get("username", "")
        ).strip()

        if not recipient_id:
            logger.info("No qualified DM recipient available")
            return

        intensity = action.get("intensity", config.MIN_INTENSITY_LEVEL)
        candidate_topics = recipient.get("topics")
        if isinstance(candidate_topics, list) and candidate_topics:
            topic = str(candidate_topics[0])
        else:
            topic = action.get("topic", "coordination")

        seed = action.get("seed") or f"Share a concrete mechanism update on {topic}."
        dm_result = await generator.make_dm_copy(
            seed,
            topic=topic,
            recipient=recipient,
            intensity=intensity,
        )

        if "error" in dm_result:
            logger.error("DM generation failed: %s", dm_result.get("error"))
            return

        dm_text = dm_result.get("content", "").strip()
        if not dm_text:
            logger.info("DM copy empty; skipping send")
            return

        dm_meta = {
            "recipient": recipient.get("username"),
            "recipient_id": recipient_id,
            "topic": topic,
            "intensity": intensity,
        }
        if action.get("reply_to_event_id"):
            dm_meta["reply_to_event_id"] = action["reply_to_event_id"]

        if not config.LIVE or not x_client or not x_client.is_healthy():
            logger.info("LIVE disabled or X client unavailable; DM will not be sent")
            dm_meta["dry_run"] = True
            await _log_action("value_dm_drafted", {**dm_meta, "preview": dm_text[:140]})
            return

        success = await x_client.send_dm(recipient_id, dm_text)
        if success:
            selector.mark_dm_sent(recipient_id)
            await _log_action("value_dm_sent", {**dm_meta, "characters": len(dm_text)})
            with get_db_session() as session:
                memory_service.record_interaction(
                    session,
                    user_id=recipient_id,
                    handle=recipient.get("username"),
                    kind="dm_sent",
                    topic=topic,
                )
            logger.info("Sent value-first DM to %s", recipient.get("username", recipient_id))
        else:
            logger.warning("DM send returned failure for %s", recipient_id)

    except Exception as exc:
        logger.error("Value DM job failed: %s", exc)


async def discovery_job():
    """Propose new voices/keywords from real engagement, pending human review.

    Proposals never take effect on their own: they are ledgered and sit
    in the store until approved via POST /api/discoveries/{id}/decision.
    """
    try:
        ledger = get_ledger()
        filed = 0
        with get_db_session() as session:
            existing = {
                (p.kind, p.value.lower())
                for p in session.query(DiscoveryProposal).all()
            }
            known_voices = perception_service.known_influencers()
            known_keywords = perception_service.known_keywords()

            # Voices: accounts we keep genuinely interacting with.
            relationships = (
                session.query(Relationship)
                .filter(lambda r: r.interaction_count >= 3)
                .all()
            )
            for rel in relationships:
                handle = (rel.handle or "").strip()
                if not handle:
                    continue
                if handle.lower() in known_voices or ("influencer", handle.lower()) in existing:
                    continue
                proposal = DiscoveryProposal(
                    kind="influencer",
                    value=handle,
                    evidence={
                        "interactions": rel.interaction_count,
                        "sentiment": rel.sentiment_score,
                        "topics": list(rel.topics),
                    },
                )
                session.add(proposal)
                ledger.record("discovery_proposal", {
                    "id": proposal.id, "kind": proposal.kind,
                    "value": proposal.value, "evidence": proposal.evidence,
                })
                filed += 1

            # Keywords: topics that repeatedly earn high J-scores.
            topic_counts: Dict[str, int] = {}
            high_j_tweets = (
                session.query(Tweet)
                .filter(lambda t: (t.j_score or 0) > 0.5, lambda t: bool(t.topic))
                .all()
            )
            for tweet in high_j_tweets:
                topic_counts[tweet.topic] = topic_counts.get(tweet.topic, 0) + 1
            for topic, count in topic_counts.items():
                if count < 2:
                    continue
                if topic.lower() in known_keywords or ("keyword", topic.lower()) in existing:
                    continue
                proposal = DiscoveryProposal(
                    kind="keyword", value=topic,
                    evidence={"high_j_tweets": count},
                )
                session.add(proposal)
                ledger.record("discovery_proposal", {
                    "id": proposal.id, "kind": proposal.kind,
                    "value": proposal.value, "evidence": proposal.evidence,
                })
                filed += 1

            session.commit()

        if filed:
            logger.info(f"Filed {filed} discovery proposals for human review")

    except Exception as e:
        logger.error(f"Discovery job failed: {e}")


async def perception_job():
    """Run the perception ingest loop."""
    global _perception_state

    try:
        with get_db_session() as session:
            # Human-approved discoveries widen perception before each scan.
            perception_service.apply_approved_discoveries(session)
            total = await perception_service.ingest(
                session,
                x_client=x_client if x_client and x_client.is_healthy() else None,
                since_id=_perception_state.get("x_mentions_since_id"),
                timeline_token=_perception_state.get("x_timeline_token"),
            )
            _perception_state = perception_service.last_state
        payload = perception_service.last_payload

        # Fold what was seen into the durable world model so knowledge of
        # the environment outlives the scan.
        try:
            if isinstance(payload, dict):
                get_world_model().observe_perception(payload)
        except Exception as exc:
            logger.error(f"World model update failed: {exc}")
        counts = perception_service.last_counts
        mentions = payload.get("x", {}).get("mentions", []) if isinstance(payload, dict) else []
        mention_velocity = counts.get("x_mentions") if isinstance(counts, dict) else None
        if mentions or mention_velocity:
            await crisis_service.evaluate_mentions(
                mentions,
                multiplexer=multiplexer,
                velocity=mention_velocity,
            )
        logger.info(
            "perception_job_completed",
            extra={"total": total, "state": _perception_state},
        )
        return total
    except Exception as e:
        logger.error(f"Perception job failed: {e}")
        return 0


async def crisis_watch_job():
    """Monitor crisis status and log current mode."""
    if crisis_service.is_paused():
        logger.info("crisis_watch status=PAUSED reason=%s", crisis_service.reason)
    else:
        logger.info("crisis_watch status=NORMAL")

async def analytics_pull_job():
    """Pull analytics and update metrics"""
    try:
        result: Dict[str, Any] | None = None
        with get_db_session() as session:
            result = await analytics_service.pull_and_update_metrics(session, x_client)
            optimizer.experiments.update_arm_rewards(session)
            selector.record_outcome(result)
            await _log_action("analytics_updated", result)
            logger.info(f"Analytics updated: {result}")

        if result is not None:
            await crisis_service.update_metrics(
                source="analytics",
                multiplexer=multiplexer,
                authority=result.get("authority"),
                velocity=result.get("updated_count"),
                metadata={"j_score": result.get("j_score")},
            )

    except Exception as e:
        logger.error(f"Analytics pull job failed: {e}")

async def kpi_rollup_job():
    """Calculate and store KPIs"""
    try:
        with get_db_session() as session:
            # Calculate KPIs for the last hour
            end_time = datetime.now(UTC)
            start_time = end_time - timedelta(hours=1)
            
            kpi_service.calculate_and_store_kpis(session, start_time, end_time)
            await _log_action("kpis_calculated", {"period": "1h"})
            logger.info("KPIs calculated and stored")
            
    except Exception as e:
        logger.error(f"KPI rollup job failed: {e}")

async def follower_snapshot_job():
    """Snapshot the follower count measured by the authenticated X API.

    A count is recorded only when the platform returns one. When the client
    or API is unavailable the snapshot is skipped and the gap is logged as
    ``follower_snapshot_unavailable`` — growth analytics must see a missing
    measurement, never a placeholder.
    """
    try:
        follower_count = None
        reason = "x_client_unavailable"
        if x_client:
            follower_count = await x_client.get_follower_count()
            reason = "platform_measurement_unavailable"

        if follower_count is None:
            await _log_action("follower_snapshot_unavailable", {"reason": reason})
            logger.info("Follower snapshot skipped: %s", reason)
            return

        with get_db_session() as session:
            analytics_service.create_follower_snapshot(session, follower_count)
        await _log_action(
            "follower_snapshot",
            {"count": follower_count, "source": "x_api_v2_get_me_public_metrics"},
        )
        logger.info(f"Follower snapshot created: {follower_count}")

    except Exception as e:
        logger.error(f"Follower snapshot job failed: {e}")

async def nightly_reflection_job():
    """Perform nightly reflection and generate improvement note"""
    try:
        # Values check: a constitution that changed underneath a running
        # process disarms live posting before any further learning.
        constitution_guard.verify()

        # Forecast audit: how well have reception predictions matched
        # reality? Ledgered so calibration drift is visible over time.
        try:
            with get_db_session() as session:
                accuracy = reception_predictor.prediction_accuracy(session)
            if accuracy.get("pairs"):
                get_ledger().record("prediction_accuracy", accuracy)
        except Exception as exc:
            logger.error(f"Prediction accuracy audit failed: {exc}")

        with get_db_session() as session:
            improvement_note = await reflection_service.generate_reflection_async(session)
            await _log_action("nightly_reflection", {"note": improvement_note})
            logger.info(f"Nightly reflection completed: {improvement_note}")

    except Exception as e:
        logger.error(f"Nightly reflection job failed: {e}")

async def dream_consolidation_job():
    """Merge near-duplicate lessons into sharper ones during idle hours."""
    try:
        with get_db_session() as session:
            result = await consolidation_service.consolidate(session)
        if result.get("clusters_merged"):
            logger.info(f"Dream consolidation: {result}")
    except Exception as e:
        logger.error(f"Dream consolidation job failed: {e}")


async def weekly_planning_job():
    """Perform weekly planning and update OKRs"""
    try:
        with get_db_session() as session:
            plan = await planner_service.create_weekly_plan(session)
            await _log_action("weekly_planning", plan)
            logger.info("Weekly planning completed")

            # State-of-the-mind digest: is this mind actually improving?
            digest = digest_service.build(session, reception_predictor)
            await _log_action("weekly_digest", {
                "calibration_pairs": digest["calibration"].get("pairs", 0),
                "pending": digest["pending_human_decisions"],
            })

            # Propose (never apply) new bandit arms; approvals widen the
            # action space, and only at the next cycle.
            digest_service.propose_experiments(session, optimizer.experiments)
            digest_service.apply_approved_experiments(session, optimizer.experiments)

            # Update self-model
            await self_model_service.update_self_model()

    except Exception as e:
        logger.error(f"Weekly planning job failed: {e}")

async def initial_activity():
    """Perform initial activity when starting in LIVE mode"""
    try:
        if not config.LIVE or not x_client:
            return
        
        logger.info("Performing initial activity...")
        
        # Post one proposal within 5 minutes
        await asyncio.sleep(random.randint(60, 300))  # 1-5 minutes
        await post_proposal_job()
        
        # Reply to 2 mentions
        await asyncio.sleep(random.randint(30, 120))  # 30s-2min
        await reply_mentions_job()
        
        logger.info("Initial activity completed")
        
    except Exception as e:
        logger.error(f"Initial activity failed: {e}")

def _calculate_relevance(text: str, term: str) -> int:
    """Calculate relevance score (1-10) for a tweet"""
    text_lower = text.lower()
    term_lower = term.lower()
    
    score = 0
    
    # Direct term match
    if term_lower in text_lower:
        score += 3
    
    # Related keywords
    related_keywords = {
        "mechanisms": ["system", "process", "framework", "structure"],
        "coordination": ["collaborate", "organize", "align", "sync"],
        "energy": ["power", "fuel", "renewable", "efficiency"],
        "policy": ["regulation", "law", "governance", "rule"]
    }
    
    keywords = related_keywords.get(term_lower, [])
    for keyword in keywords:
        if keyword in text_lower:
            score += 1
    
    # Question marks (indicates discussion potential)
    if "?" in text:
        score += 1
    
    # Length check (substantial content)
    if len(text) > 100:
        score += 1
    
    return min(score, 10)

def _merge_signal_meta(base: Dict[str, Any], signals: Dict[str, Any]) -> None:
    """Merge structured signal metadata into the base dictionary."""

    if not signals:
        return

    for key, value in signals.items():
        if isinstance(value, list):
            if key in base and isinstance(base[key], list):
                base[key].extend(value)
            else:
                base[key] = list(value)
        else:
            base[key] = value


async def _log_action(kind: str, meta: Dict[str, Any]):
    """Log an action to the database"""
    try:
        with get_db_session() as session:
            rejected = analytics_service.record_structured_outcome(session, kind, meta)
            if rejected:
                meta = {**meta, "outcome_claims_rejected": rejected}
            action = Action(kind=kind, meta_json=meta)
            session.add(action)
            session.commit()
    except Exception as e:
        logger.error(f"Failed to log action {kind}: {e}")

def get_uptime() -> str:
    """Get system uptime"""
    uptime = datetime.now(UTC) - start_time
    hours = int(uptime.total_seconds() // 3600)
    minutes = int((uptime.total_seconds() % 3600) // 60)
    return f"{hours}h {minutes}m"

def get_scheduler_status() -> Dict[str, Any]:
    """Get scheduler status"""
    if not scheduler:
        return {"running": False}
    
    jobs = []
    for job in scheduler.get_jobs():
        next_run = job.next_run_time
        jobs.append({
            "id": job.id,
            "next_run": next_run.isoformat() if next_run else None
        })
    
    return {
        "running": scheduler.running,
        "jobs": jobs,
        "uptime": get_uptime()
    }
