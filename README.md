# DaLeoBanks - Autonomous AI Agent

## Local open-source AI

Install Ollama, start its server with `OLLAMA_NO_CLOUD=1`, then run:

```bash
ollama pull qwen3.5:4b
ollama pull nomic-embed-text
```

Copy `.env.example` to `.env`. Local chat and embeddings use the loopback
OpenAI-compatible API; the OpenAI SDK is only the protocol client. Ollama,
llama.cpp, vLLM and LocalAI can serve this protocol. Local failure degrades to
existing templates/hash memory, with no paid model fallback. An existing
`OPENAI_API_KEY` does not select a paid provider. For offline fixtures set
`LLM_PROVIDER=template` and `EMBEDDINGS_PROVIDER=hash`.

See the Kernel's [open-source stack](https://github.com/dababiyoda/uniimente-kernel/blob/dfc1f3394060226023c92140bfcb6a7b322f129e/docs/OPEN_SOURCE_STACK.md)
for researched licenses, hardware estimates, remaining platform costs and
migration boundaries. Model downloads and compute still need disk, RAM and electricity.

## SR-001 shared bridge recovery (draft, 2026-09-08)

This bounded repair starts from main ed5e95d7f48e006d180b972efe138179325c31d2.
Historical operating claims below are not established by this package. No live
Twitter/X operation, deployment, credentials, founder authentication, economic
outcome, CMC or VDM is authorized or claimed here.

The consumer imports one canonical Kernel boundary package, revision
3e059c20331d96e05a44daac1b097896aaabde93 (uniimente-kernel-boundaries 0.1.1), pinned
in requirements.txt and pyproject.toml. services/bridge_security.py and
services/kernel_contracts.py are temporary import adapters, not security mirrors;
their headers define source, owner, supported versions, expiry/removal and refusal.
Kernel contracts/adapters/events/provenance own shared meaning and durable truth.
DALEOBANKS retains its domain models and consumer composition. The old transport
and translation implementations remain in Git as historical alternatives.

WMI #33 requires JWT plus signed-body admission. The linked WMI consumer draft
retains both checks and adds transport v2 context/response binding and durable
idempotency. This producer supplies an explicitly configured synthetic JWT,
signs the exact body, refuses redirects, verifies the actual response bytes and
context, and preserves returned identity, observation time and dissent. It never
issues credentials. Shared keys prove possession only, not isolation or Alfonso's
identity. Missing keys/JWT/state/anchor/principal, unsupported protocol or schema,
tampering and conflicting identities fail closed. A retry has a new transport
nonce with the same logical operation key and payload; response replay protection
survives consumer-process replacement.

HTTP mode is allowed only in explicit synthetic-localhost composition. The
required test settings are UNIIMENTE_BRIDGE_MODE=synthetic-localhost, a loopback
WEALTHMACHINE_URL, and isolated signing/JWT/state/constitutional-anchor/principal
fixtures. These settings authorize no live routing. Direct organ HTTP remains
refused until canonical Kernel mediation is composed and reviewed. Do not weaken
WMI or restore unsigned admission to migrate an old client.

Bounded checks: tests/test_shared_response_boundary.py,
tests/test_signed_bridge_client.py, tests/test_wealthmachine_http.py and
tests/test_kernel_contract_parity.py; real producer-consumer restart testing
lives in WMI tests/test_shared_consumer_integration.py. See
tests/evidence/shared-recovery and the Kernel SR-001 adoption handoff for pins,
commands, counts, warnings and dependency order. At the pinned Kernel 0.1.1
revision above, the four focused files pass 33 tests (0.28s); broad execution
remains blocked as described below. This is consumer regression evidence only.

The broad suite is **BLOCKED/INCOMPLETE**, not passing: two runs triggered the
environment's safety review over api.twitter.com access. A Python test-only
deny-egress guard was added, but the second attempt was also blocked; its
effectiveness is not established. No further broad rerun is justified here.
Use an independently isolated OS/container offline runner after inspecting the
network fixtures. Do not treat fallback dependencies, a monkeypatch or blocked
output as evidence of safe external operation. Docker image build/run remains
unverified separately. No default-branch repair follows from this draft.

Adoption order: Kernel boundary review, WMI #33 dependency, then the linked WMI
consumer and this producer as one compatibility gate. No merge is authorized.
Rollback before activation is to leave the existing branches untouched. A later
authorized sandbox rollback must stop writers, preserve history/head and all
obligations, and refuse unsupported history; never erase a state file or restore
permissive transport to make startup green. The September 5 two passes govern;
these are implementation checks, not a new architecture or third formal pass.

DaLeoBanks is a production-grade, self-evolving AI agent that operates on Twitter/X. The stack pairs a Python FastAPI backend (agent logic, scheduler, persona management) with a Node/Express + Vite frontend that proxies requests to the backend.

## Run it

```bash
python -m daleobanks run          # works with no config: runs the canon
python -m daleobanks canon        # what the defaults actually contain

cp founder_declaration.example.yaml founder_declaration.yaml
# fill in the six campaign fields, the owned destination, and your surfaces

python -m daleobanks validate    # names every decision you have not made
python -m daleobanks preflight   # what is authorized, what is blocked
python -m daleobanks run         # one full cycle, shadow only
python -m daleobanks report      # the status report, computed from the store
```

### First run

Open the dashboard and it takes you to **Setup**, or run `python -m daleobanks`
in a terminal. Setup asks for your social accounts, where your audience lives, a
budget ceiling, and a first source, and shows how every repository in the
machine is connected. Answers go to `founder_declaration.yaml`, which is not
committed. It never asks for passwords or keys, and every account starts in
shadow mode.

The Setup page needs an operator token to save: set `ADMIN_TOKEN` and
`JWT_SECRET` in your environment to long random strings (32 or more characters)
of your own.

### Recording what actually happened

```bash
python -m daleobanks record                 # every event and its required fields
python -m daleobanks record participant --data '{"handle_ref": "p-001", "purposes": ["cohort"], "retention_until": "2027-12-31"}'
python -m daleobanks record sale --data @sale.json
python -m daleobanks find "remittance fees" # search past content, corrections flagged
```

Participants, consent, advancement, owned relationships, sales, refunds,
collaborations, handoffs, corrections, and cohorts. This writes to the local
store only: it contacts no one, charges no one, and publishes nothing. Use a
pseudonymous `handle_ref`, never a name or address. Records persist in
`data/agent_store.jsonl`, which is not committed.

### Opus Maximus: the blueprint and the gate

```bash
python -m daleobanks opus        # what the work has done outside itself
python -m daleobanks blueprint   # all 62 components, tier by tier, as Markdown
python -m daleobanks advance --component "one daily edition" --to SKETCHED
python -m daleobanks prove   --component "one reconciled sale" --tier real_payment \
                             --ref "invoice 0001 paid by <customer>, settled <date>"
python -m daleobanks harvest --component "<name>" --lesson "<what it taught>"
python -m daleobanks kill    --component "<name>" --reason "<why>"
```

The blueprint is complete; advancement is gated. While more than twelve
components sit built-but-unproven, `advance` refuses and `opus` names the
cheapest real-world test instead. `prove` refuses repository paths,
simulations, and mocks: only an outside consequence moves a component to
PROVEN. Refusals print `{"ok": false, "refused": ...}` and exit 2. Set
`LOG_LEVEL=INFO` to see diagnostics on stderr. The full map is
[docs/DALEOBANKS_OPUS_MAXIMUS.md](docs/DALEOBANKS_OPUS_MAXIMUS.md).

With no declaration file at all it runs anyway, on the mandate's own canon:
the UNIIMENTE flagship channel and its topic mix, the three community
pillars, the four-stop rabbit hole with an opposing case and an off-ramp at
every stop, the 8:00 PM daily edition's seven sections, and five candidate
shared primitives. What canon cannot supply is what canon cannot know — the
handle, the destination, the budget, the source packet — so it seeds the
structure, refuses the rest, and names the four.

The public UNIIMENTE channel is a media surface beneath DALEOBANKS. It is not
the Golden Kernel and carries no constitutional authority; the canon record
says so in a field, because that is the most expensive confusion available.

`validate` refuses an incomplete declaration and names the missing field,
because a default is a decision nobody made. `run` goes source → claim →
content → localization → shadow receipt → campaign predeclaration → next
move, and stops at whatever the declaration does not support rather than
inventing it.

Two things the declaration cannot do. It cannot raise authority: every
surface is seeded `SHADOW` with `SHADOW_ONLY` authorization, and live
publication still needs the separate approval and capability path. And it
cannot flatter the report — `report` is computed from the durable store, so
it will tell you a full cycle ran and that nothing went live, in the same
breath, because both are true.

## Canonical product direction

The current X agent is only the first operating surface of the larger DALEOBANKS product.

DALEOBANKS is being developed toward a **global lifestyle brand, multilingual media network, community and commerce system, early cash engine for UNIIMENTE, opportunity-sensing organ, distribution network, collaboration platform, and long-horizon civilization-seeding institution**.

Its permanent mission is the **Infinite Goal Chase**: help reduce the distance and time between Alfonso Lopez's active lawful aspirations and verified reality, then use achieved capability as substrate for harder aspirations. For material aspiration planning, use the Backcast-GPS-based aspiration acceleration protocol and prioritize shared primitives, real evidence, ethical influence, collaboration, distributed capability, and durable progress over vanity activity.

The current runtime does **not** prove that all of those future capabilities already exist.

Read these documents before making material changes to DALEOBANKS identity, product direction, media architecture, multilingual expansion, monetization, community strategy, aspiration planning, influence campaigns, autonomy, Venture Cell routing, or relationship to UNIIMENTE:

- [Canonical DALEOBANKS Lifestyle Brand, Media Network, and Civilization-Seeding Architecture](docs/DALEOBANKS_MEDIA_BRAND_ARCHITECTURE.md)
- [DALEOBANKS Infinite Goal Chase](docs/DALEOBANKS_INFINITE_GOAL_CHASE.md)
- [DALEOBANKS Infinite Aspiration Chase and Acceleration Protocol](docs/DALEOBANKS_ASPIRATION_ACCELERATION_PROTOCOL.md)
- [DALEOBANKS Founder Intent Lineage](docs/DALEOBANKS_FOUNDER_INTENT_LINEAGE.md)
- [DALEOBANKS Opus Maximus blueprint](docs/DALEOBANKS_OPUS_MAXIMUS.md)
- [Safety and Rollout](docs/SAFETY_AND_ROLLOUT.md)
- [Idea Refinery and Venture Cockpit](docs/IDEA_REFINERY.md)
- [Constitution](constitution.md)

The architecture docs preserve the intended destination. The code and tests remain the source of truth for what the current runtime demonstrably does.

## Features
- 24/7 autonomous operation with persona-driven content generation
- Thompson-sampling optimization, analytics, and reflection loops
- FastAPI backend with REST and WebSocket support
- React + Vite frontend served through an Express proxy that also spawns the backend

## Prerequisites
- Python 3.11+
- Node.js 18+
- Twitter/X API credentials (for live posting)
- [Ollama](https://github.com/ollama/ollama) with `qwen3.5:4b` (local AI; no paid key required)

## Environment variables
Copy `.env.example` to `.env` and fill in the required secrets:

```bash
cp .env.example .env
```

Key variables:
- **LLM_PROVIDER**, **LLM_BASE_URL**, **LLM_MODEL** for local AI; **X_* tokens** only for optional live Twitter access
- **ADMIN_TOKEN** and **JWT_SECRET** for admin/auth endpoints
- **LIVE** toggles autonomous posting; keep `false` for local testing
- **PORT/BACKEND_PORT** control the Express proxy and Python backend ports
- **PLATFORM_WEIGHTS, ENABLE_* flags** tune platform routing and feature toggles

## Installation
Install dependencies once per machine:

```bash
# Python (creates local venv)
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# Node
npm install
```

## Running locally
The Express dev server will spawn the FastAPI backend and proxy requests.

```bash
# From the project root
source venv/bin/activate
npm run dev
```

- Frontend + proxy: http://localhost:${PORT:-5000}
- Backend direct (if needed): http://localhost:${BACKEND_PORT:-5001}

### Production build
Bundle the frontend/server and run in production mode:

```bash
npm run build
NODE_ENV=production PORT=5000 BACKEND_PORT=5001 npm start
```

## Replit deployment
A ready-to-use configuration is included:
- `.replit` uses module-based config (`nodejs-20`, `python-3.11`, `web`) — no `replit.nix` needed.
- The **Run** button executes the "Full Stack" workflow: `scripts/replit-start.sh` installs deps and starts the combined stack, waiting on port 5000.
- Publishing is preconfigured as a **Reserved VM** deployment (the agent is a stateful 24/7 scheduler): the build step compiles the client/server bundle and installs Python deps, and `scripts/replit-deploy.sh` runs the production stack with port 5000 mapped to 80.

Steps:
1) Create a Replit from this repo.
2) Add secrets in the Replit **Secrets** pane (`OPENAI_API_KEY`, X tokens, `ADMIN_TOKEN`, `JWT_SECRET`; see `.env.example` for the full list). Keep `LIVE` unset/false until you deliberately arm it.
3) Click **Run** for development, or **Deploy → Reserved VM** to publish. Deployment secrets are configured separately in the deployment pane.

## Health checks & smoke tests
After the stack is running:
- Backend health: `curl http://localhost:5001/api/health`
- Proxied health (through Express): `curl http://localhost:5000/api/health`
- Config snapshot: `curl http://localhost:5001/config`

## Project structure
- `app.py` – FastAPI application and scheduler bootstrap
- `server/index.ts` – Express/Vite server that spawns and proxies the backend
- `client/` – React frontend
- `services/` – Backend services (e.g., persona, analytics, websearch)
- `scripts/` – Replit helper scripts
- `tests/` – Pytest suite (`tests/stubs/` holds offline dependency stubs)
- `docs/` – Operational documentation

## Safety & operations notes
- Keep `LIVE=false` until credentials and guardrails are fully validated.
- Update `ALLOWED_ORIGINS` and `ALLOWED_IPS` before exposing publicly.
- Rotate `ADMIN_TOKEN` and `JWT_SECRET` regularly in production.
- Every publish, identity change, lesson, and gate decision is recorded in a
  tamper-evident decision ledger (`data/decision_ledger.jsonl`). A broken
  chain or repeated job failures automatically disarm live posting. See
  [docs/SAFETY_AND_ROLLOUT.md](docs/SAFETY_AND_ROLLOUT.md) for the safety
  spine and the discipline for rolling out new platforms.
