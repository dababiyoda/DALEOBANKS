"""First-run setup: what the founder owns, and what the machine is made of.

One place asks for the decisions only the founder can make and writes
``founder_declaration.yaml``, which git ignores. The browser page and the
terminal interview both use it.

It never asks for a password, key, or email, and finishing it authorizes
nothing: every account starts in shadow mode.
"""

from __future__ import annotations

import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from services.account_registry import _SECRET_SHAPED
from services.institution import DEFAULT_DECLARATION_PATH, Declaration
from services.media_operating_system import SOURCE_CLASSES

PLATFORMS = (
    "youtube", "x", "instagram", "tiktok", "facebook", "threads", "linkedin",
    "bluesky", "mastodon", "twitch", "pinterest", "reddit", "snapchat",
)
# Only X has a live adapter in this codebase (services/multiplexer.py).
CAN_POST_ONCE_AUTHORIZED = frozenset({"x"})
X_CREDENTIALS = ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET")

# Every repository in the machine and how it is joined to this one today.
# LINKED: code here uses it. SEPARATE: runs alone, nothing joins it yet.
# REFERENCE: used while building, never run. EMPTY: holds no program yet.
MACHINE = (
    ("uniimente-kernel", "core", "LINKED",
     "The authority layer. Its contract package installs with DALEOBANKS."),
    ("DALEOBANKS", "core", "LINKED",
     "Public voice, media, and distribution. You are here."),
    ("WealthMachineIntelligence", "organ", "LINKED",
     "Judges business opportunities. The link works in local test mode only; "
     "live use waits on a Kernel-mediated connection."),
    ("PumpStation", "organ", "SEPARATE",
     "Memecoin coordination prototype. Needs MongoDB. DALEOBANKS can prepare "
     "an introduction but nothing is sent."),
    ("RAILSCOUT", "organ", "EMPTY",
     "Perception and evidence. No program in the repository yet."),
    ("RESEARCH-IN", "organ", "SEPARATE", "Research paper platform."),
    ("VoiceStudio", "tool", "SEPARATE", "Local voice and dubbing studio."),
    ("hyperframes", "tool", "SEPARATE", "Turns HTML into video."),
    ("gods-eye-view-EGGREGORE-TOOL", "tool", "SEPARATE",
     "Public-source world map."),
    ("egregore", "tool", "SEPARATE", "Shared memory for people and agents."),
    ("REA-Reverse-Engineering-Anything", "tool", "SEPARATE",
     "Software analysis tool."),
    ("agent-skills", "reference", "REFERENCE", "Engineering skills for agents."),
    ("knowledge-work-plugins", "reference", "REFERENCE",
     "Role plugins for Claude."),
    ("build-your-own-x", "reference", "REFERENCE", "Build-it-yourself guides."),
)

_HANDLE = re.compile(r"@?[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_FEDIVERSE = re.compile(r"@[A-Za-z0-9_]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


class OnboardingError(ValueError):
    """An answer that cannot be saved, said so the founder can fix it."""


def _line(value: Any, label: str, *, limit: int = 300) -> str:
    text = str(value or "").strip()
    if "\n" in text or len(text) > limit:
        raise OnboardingError(f"{label} must be one line under {limit} characters")
    if _SECRET_SHAPED.search(text):
        raise OnboardingError(f"{label} looks like a password or key; never enter one here")
    return text


def _handle(platform: str, value: Any) -> str:
    text = _line(value, "handle")
    if platform == "mastodon" and _FEDIVERSE.fullmatch(text):
        return text
    if not _HANDLE.fullmatch(text):
        raise OnboardingError(
            f"{text!r} is not a handle. Enter only the account name, such as "
            f"@uniimente. Not an email, link, or password"
        )
    return "@" + text.lstrip("@")


def _accounts(rows: Any, current: Declaration) -> List[Dict[str, Any]]:
    if not isinstance(rows, list):
        raise OnboardingError("accounts must be a list")
    template = {k: v for k, v in Declaration.canonical().accounts[0].items()
                if k not in ("name", "platform", "handle", "language")}
    known = {(a.get("platform"), str(a.get("handle", "")).lower()): a
             for a in current.accounts}
    accounts: List[Dict[str, Any]] = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not str(row.get("handle") or "").strip():
            continue
        platform = str(row.get("platform") or "").strip().lower()
        if platform not in PLATFORMS:
            raise OnboardingError(f"platform must be one of {', '.join(PLATFORMS)}")
        handle = _handle(platform, row["handle"])
        language = str(row.get("language") or "en").strip().lower()
        if not re.fullmatch(r"[a-z]{2,3}(-[a-z0-9]{2,8})?", language):
            raise OnboardingError("language must be a code such as en, es, or pt")
        key = (platform, handle.lower())
        if key in seen:
            raise OnboardingError(f"{platform} {handle} is listed twice")
        if row.get("owned") is not True:
            raise OnboardingError(f"confirm that you own {platform} {handle}")
        seen.add(key)
        # Keep whatever was already tuned by hand for this account.
        accounts.append({**template, **known.get(key, {"name": f"{platform} {handle}"}),
                         "platform": platform, "handle": handle, "language": language})
    if not accounts:
        raise OnboardingError("add at least one account you own")
    return accounts


def _source(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, dict) or not any(
            str(row.get(k) or "").strip() for k in ("title", "url", "text", "claim")):
        return None
    source = {k: _line(row.get(k), k) for k in ("title", "url", "publisher")}
    source["text"] = str(row.get("text") or "").strip()
    claim = _line(row.get("claim"), "claim", limit=500)
    topic = _line(row.get("topic"), "topic")
    missing = [k for k, v in {**source, "claim": claim, "topic": topic}.items() if not v]
    if missing:
        raise OnboardingError("the first source still needs: " + ", ".join(missing))
    if not re.match(r"https?://[^/\s]+", source["url"]):
        raise OnboardingError("the source link must start with http:// or https://")
    source["source_class"] = str(row.get("source_class") or "public_discussion")
    if source["source_class"] not in SOURCE_CLASSES:
        raise OnboardingError(f"source type must be one of {', '.join(sorted(SOURCE_CLASSES))}")
    source["evidence_status"] = "CHECKED" if row.get("checked") is True else "DISCOVERED"
    return {"topic": topic, "claim": claim, "discovery_source": "direct",
            "region": "global", "sources": [source]}


def save(answers: Dict[str, Any], path: str = DEFAULT_DECLARATION_PATH) -> Declaration:
    """Validate every answer, then write them all at once or not at all."""
    import yaml

    current = Declaration.load(path)
    accounts = _accounts(answers.get("accounts"), current)
    destination = _line(answers.get("destination"), "destination")
    ceiling = answers.get("budget_ceiling") or 0
    if (isinstance(ceiling, bool) or not isinstance(ceiling, (int, float))
            or not math.isfinite(ceiling) or ceiling < 0):
        raise OnboardingError("the budget must be a number, zero or more")
    packet = _source(answers.get("source")) or dict(current.source_packet)

    declaration = {
        "founder": current.founder, "timezone": current.timezone,
        "campaign": {
            **current.campaign,
            "resource_ceiling": (
                f"USD {ceiling:g} planning ceiling; each spend still needs approval"
                if ceiling else "USD 0 — no spend authorized"),
        },
        "accounts": accounts,
        "owned_audience": {**current.owned_audience, "destination": destination},
        "budget": {**current.budget, "ceiling": float(ceiling), "currency": "USD"},
        "source_packet": packet,
        "languages": list(dict.fromkeys(a["language"] for a in accounts)),
    }
    target = Path(path).resolve()
    fd, temporary = tempfile.mkstemp(dir=target.parent, prefix=".onboarding-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            yaml.safe_dump(declaration, handle, sort_keys=False, allow_unicode=True)
        os.replace(temporary, target)
    except BaseException:
        os.unlink(temporary)
        raise
    return Declaration.load(path)


def answers(path: str = DEFAULT_DECLARATION_PATH) -> Dict[str, Any]:
    """What is already saved, shaped the way ``save`` accepts it."""
    current = Declaration.load(path)
    saved = os.path.exists(path)
    packet = current.source_packet
    source = dict((packet.get("sources") or [{}])[0])
    return {
        "accounts": [
            {"platform": a.get("platform", ""), "handle": a.get("handle", ""),
             "language": a.get("language", "en"),
             "owned": saved and bool(a.get("handle"))}
            for a in current.accounts if a.get("handle")],
        "destination": str(current.owned_audience.get("destination") or ""),
        "budget_ceiling": float(current.budget.get("ceiling") or 0),
        "source": {
            **{k: source.get(k, "") for k in ("title", "url", "publisher", "text")},
            "source_class": source.get("source_class", "public_discussion"),
            "checked": source.get("evidence_status") in ("CHECKED", "SUPPORTED"),
            "topic": packet.get("topic", "") if source else "",
            "claim": packet.get("claim", ""),
        },
    }


def machine(root: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Each repository, whether it sits next to this one, and how it joins."""
    here = Path(__file__).resolve().parents[1]
    root = root or here.parent
    beside = {p.name.lower() for p in root.iterdir() if (p / ".git").exists()}
    return [{"repo": repo, "group": group, "state": state, "purpose": purpose,
             "downloaded": repo == "DALEOBANKS" or repo.lower() in beside}
            for repo, group, state, purpose in MACHINE]


def status(path: str = DEFAULT_DECLARATION_PATH) -> Dict[str, Any]:
    """Progress only. Safe for an unauthenticated page: no answer is echoed."""
    current = Declaration.load(path)
    saved = os.path.exists(path)
    owned = [a for a in current.accounts if str(a.get("handle") or "").strip()]
    platforms = sorted({a["platform"] for a in owned}) if saved else []
    steps = [
        {"id": "accounts", "title": "Your social accounts", "done": saved and bool(owned),
         "why": "Each account runs in every cycle, in shadow mode."},
        {"id": "destination", "title": "Where your audience lives",
         "done": bool(str(current.owned_audience.get("destination") or "").strip()),
         "why": "A place you own, such as an email list or community."},
        {"id": "budget", "title": "Budget ceiling",
         "done": float(current.budget.get("ceiling") or 0) > 0,
         "why": "At zero the goal loop will not run. It never permits spending by itself."},
        {"id": "source", "title": "First source",
         "done": bool(current.source_packet.get("sources")),
         "why": "Without one there is nothing to publish about."},
    ]
    return {
        "complete": steps[0]["done"],  # the only step setup cannot do without
        "steps": steps,
        "platforms": [{
            "platform": p,
            "posting": (
                "NOT_BUILT" if p not in CAN_POST_ONCE_AUTHORIZED
                else "NEEDS_YOUR_AUTHORIZATION" if all(os.getenv(k) for k in X_CREDENTIALS)
                else "NEEDS_LOGIN_KEYS"),
        } for p in platforms],
        "machine": machine(),
        "publishing": "SHADOW_ONLY",
    }


__all__ = [
    "MACHINE", "PLATFORMS", "OnboardingError", "answers", "machine", "save", "status",
]
