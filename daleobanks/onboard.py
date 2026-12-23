"""The setup interview, for a terminal. Press Enter to keep what is shown."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable, Dict

from services.onboarding import PLATFORMS, OnboardingError, answers, machine, save

OWNER = "https://github.com/dababiyoda"
Ask = Callable[[str], str]


def _yes(ask: Ask, question: str) -> bool:
    return ask(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def interview(path: str, ask: Ask = input, say: Callable[[str], Any] = print) -> bool:
    say("Setup. Passwords, keys, and emails are never asked for. Nothing is posted.\n")
    current: Dict[str, Any] = answers(path)

    say("1. Your social accounts")
    kept = []
    for row in current["accounts"]:
        if _yes(ask, f"   Is {row['platform']} {row['handle']} yours?"):
            kept.append({**row, "owned": True})
    say(f"   Platforms: {', '.join(PLATFORMS)}")
    while platform := ask("   Add a platform (Enter when done): ").strip().lower():
        if platform not in PLATFORMS:
            say("   Not on the list above.")
            continue
        handle = ask("   Exact handle: ").strip()
        language = ask("   Language code [en]: ").strip() or "en"
        if _yes(ask, f"   You own {platform} {handle}?"):
            kept.append({"platform": platform, "handle": handle,
                         "language": language, "owned": True})
    current["accounts"] = kept

    say("\n2. Where your audience lives: an email list or community you own")
    current["destination"] = ask(
        f"   Destination [{current['destination'] or 'decide later'}]: "
    ).strip() or current["destination"]

    say("\n3. Budget ceiling in USD. Zero keeps the goal loop off.")
    raw = ask(f"   Ceiling [{current['budget_ceiling']:g}]: ").strip()
    try:
        current["budget_ceiling"] = float(raw) if raw else current["budget_ceiling"]
        save(current, path)
    except (OnboardingError, ValueError) as exc:
        say(f"\nNot saved: {exc}. Run it again to fix that.")
        return False
    say(f"\nSaved to {path}. Every account is in shadow mode.")
    say("Add your first source on the Setup page or in that file.\n")

    say("4. The rest of the machine")
    root = Path(__file__).resolve().parents[2]
    for item in machine():
        have = "here" if item["downloaded"] else "not downloaded"
        say(f"   {item['repo']}: {item['state'].lower()}, {have}. {item['purpose']}")
    missing = [i["repo"] for i in machine()
               if not i["downloaded"] and i["group"] in ("core", "organ")]
    if missing and _yes(ask, f"\n   Download {', '.join(missing)} into {root}?"):
        for repo in missing:
            done = subprocess.run(
                ["git", "clone", "--depth", "1", f"{OWNER}/{repo}", str(root / repo)])
            say(f"   {repo}: {'downloaded' if done.returncode == 0 else 'failed'}")
    return True
