"""Render the Opus Maximus blueprint from canon.

docs/DALEOBANKS_OPUS_MAXIMUS.md is this function's output, checked in. A test
compares the two, so the document cannot claim a component the canon does not
hold, or a maturity the canon does not record. Regenerate with:

    python -m daleobanks blueprint > docs/DALEOBANKS_OPUS_MAXIMUS.md
"""

from __future__ import annotations

from collections import Counter

from services.canon import OPUS_COMPONENTS
from services.compounding_ledger import (
    ARCHITECTURE_DEBT_CEILING,
    COMPOUNDING_DIMENSIONS,
    MATURITY_LEVELS,
    TIERS,
)

_HEADER = """# DALEOBANKS Opus Maximus

Generated from `services/canon.py` by `python -m daleobanks blueprint`. Do not
edit by hand; edit the canon and regenerate.

## The hierarchy

Action → Asset → System → Business → Network → Infrastructure → Opus Maximus.

The test every component answers: does this increase the capability,
knowledge, capital, proof, distribution, autonomy, or infrastructure of the
larger system? If yes, integrate it. If no, modify it, harvest what was
learned, or kill it.

The correction that governs the rest: Opus Maximus is never an excuse for
endless architecture. The work becomes maximum only through accumulated
real-world proof. Every layer must eventually produce a measurable consequence
outside the conceptual system.

## How the blueprint grows

The blueprint is complete now, so future building has a map. Recording a
component, at whatever maturity it honestly has, is never refused. What is
gated is *advancement*: moving a component into construction is refused while
more than {ceiling} components sit built-but-unproven.

| Level | Meaning | How it is reached |
|---|---|---|
| BLUEPRINT | named, placed, consequence declared | registration |
| SKETCHED | partial code or design exists | `advance` |
| BUILT | runs locally | `advance` |
| EXERCISED | run end to end on real inputs | `advance` |
| PROVEN | an outside consequence admitted as proof | `prove` with an external reference at `authorized_pilot` or above |
| HARDENED | three admitted proofs and a named failure mode survived | `harden` |

PROVEN and HARDENED cannot be reached by assertion. Internal references
(paths, simulations, mocks, shadow runs, other components) are refused as
proof. A component past its deadline without proof is forced to MODIFY,
HARVEST, or KILL; INTEGRATE is not on that list, and nothing is killed before
its lesson is harvested.

The seven dimensions: {dimensions}.

## Current state

{summary}

"""


def render_markdown() -> str:
    by_maturity = Counter(c["maturity"] for c in OPUS_COMPONENTS)
    summary = (
        f"{len(OPUS_COMPONENTS)} components. "
        + ", ".join(f"{lvl} {by_maturity.get(lvl, 0)}" for lvl in MATURITY_LEVELS)
        + ". Proven: 0 until a real outside consequence is admitted."
    )
    out = [
        _HEADER.format(
            ceiling=ARCHITECTURE_DEBT_CEILING,
            dimensions=", ".join(COMPOUNDING_DIMENSIONS),
            summary=summary,
        )
    ]
    for tier in TIERS:
        rows = [c for c in OPUS_COMPONENTS if c["tier"] == tier]
        if not rows:
            continue
        out.append(f"## {tier.capitalize()} ({len(rows)})\n\n")
        out.append(
            "| Component | Maturity | Dimensions | Proof deadline | "
            "Composes into | Expected external consequence |\n"
            "|---|---|---|---|---|---|\n"
        )
        for c in sorted(rows, key=lambda r: r["name"]):
            out.append(
                f"| {c['name']} | {c['maturity']} | "
                f"{', '.join(c['dimensions'])} | {c['proof_deadline_days']}d | "
                f"{c['parent'] or '—'} | {c['expected_external_consequence']} |\n"
            )
        out.append("\n")
    return "".join(out).rstrip() + "\n"
