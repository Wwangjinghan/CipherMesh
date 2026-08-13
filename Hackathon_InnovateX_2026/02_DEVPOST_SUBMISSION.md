# Devpost Submission Copy

Replace every bracketed placeholder before submission.

## 1. Project Title

**CipherMesh — Privacy-Aware Coordination and Netting for Autonomous Financial Agents**

## 2. Tagline

**Coordinate financial agents without exposing everything they know.**

## 3. Short Description

CipherMesh is a financial-agent coordination prototype that separates research, quantitative analysis, private risk policy and human authorization. It converts approved agent proposals into proof-bound intents, matches compatible demand, nets residual exposure and records a simulated execution lifecycle without sharing unrestricted strategy context across every participant.

**Verified P0 demo (11 August 2026):** two independently governed fixture
Agents propose BUY 100 and SELL 80 BTC/USDT. Separate resource-bound approvers
authorize the exact plans; one shared application-level batch matches 80; only
residual BUY 20 becomes a Mock Router execution job. This is simulated
execution, not a market prediction, private matching, real-money trading or
on-chain settlement claim.

## 4. Selected Track

**Track 2 — Web3 Applications, AI Agents and Real-World Use Cases**

## 5. Team Type

**`[USER REQUIRED: exact eligible team type]`**

## 6. Team Members and Affiliations

- **`[USER REQUIRED: FULL NAME]`** — `[USER REQUIRED: ROLE]`, `[USER REQUIRED: SCHOOL / ORGANIZATION]`
- **`[USER REQUIRED: FULL NAME]`** — `[USER REQUIRED: ROLE]`, `[USER REQUIRED: SCHOOL / ORGANIZATION]`
- `[USER ACTION: add or remove rows as needed]`

## 7. Primary Contact

**`[USER REQUIRED: PRIMARY CONTACT NAME]` — `[USER REQUIRED: EMAIL ADDRESS]`**

## 8. Problem Statement

Autonomous financial agents can analyze markets and propose actions, but a recommendation is not the same as authority to trade. In a multi-agent or multi-desk environment, unrestricted coordination can reveal proprietary strategy, positions, risk limits or client-sensitive context. Sending every gross instruction directly to an external venue can also duplicate operations and expose more flow than necessary.

Existing execution venues solve liquidity and settlement problems, but they do not automatically provide private role boundaries, bind a human decision to an exact agent proposal, or determine whether independently authorized intents should be matched and netted before external execution.

The challenge is to let agents coordinate useful actions while keeping analysis, risk ownership, authorization, matching, execution and audit as separate, enforceable stages.

## 9. Solution Overview

CipherMesh provides a controlled layer between specialized agent workflows and external execution infrastructure. Research, Quant and Risk roles exchange typed artifacts under explicit tool permissions. Risk can approve, revise or reject a proposal. An actionable BUY or SELL pauses for human approval that is versioned, expiring and bound to the exact proposal. A proof-provider boundary then attaches verifiable computation evidence before the intent enters a batch-auction lifecycle.

Compatible BUY and SELL intents can be matched at a prototype clearing price, reducing gross flow to residual net exposure. Only that residual becomes a downstream execution job. Today, execution uses simulated funds and a Mock Router, and settlement is a durable prototype record rather than on-chain asset delivery.

## 10. Target Users

- Digital-asset treasury and trading-operations teams coordinating multiple automated strategies.
- Asset managers, brokers and market makers exploring controlled agent-assisted workflows.
- Risk and compliance teams that need explicit approval, expiry and audit boundaries.
- Web3 infrastructure teams building proof-gated automation before connecting it to programmable settlement.

CipherMesh currently has no claimed production customers; these are the users the prototype is designed to serve.

## 11. Key Features

- **Specialized agent roles:** Research, Quant, Risk and Supervisor have distinct manifests, tools and disclosure boundaries.
- **Structured coordination:** Typed artifacts carry lineage, expiry, privacy labels and integrity digests.
- **Non-bypassable risk and HITL gates:** Actionable tasks require a valid Risk capsule and approval of the exact proposal version.
- **Proof-provider boundary:** Deterministic Fixture Proof supports offline demos, while an optional isolated EZKL path has been tested in a pinned environment.
- **Batch matching and netting:** Compatible intents can be filled internally, and only non-zero residual exposure creates an execution job.
- **Recoverable lifecycle:** Checkpoints, node journals, replay checks, leases and idempotency keys support tested single-host recovery.
- **Auditable operator experience:** A backend-connected console shows task state, artifacts, approval, event timeline, execution jobs and receipts while redacting sensitive bodies.
- **Safety-first evaluation:** Offline benchmark cases compare fixed, single-agent and dynamic multi-agent control designs without assuming that more agents are always better.

## 12. How It Works

1. A task enters the bounded Supervisor runtime.
2. Research retrieves reviewed local evidence; Quant produces a structured signal.
3. Risk evaluates the proposal using its restricted context and emits a ConstraintCapsule.
4. HOLD and rejected-risk outcomes stop with no proof or execution intent.
5. An actionable proposal pauses for human review.
6. Approval binds the proposal, supporting artifact digests, version and expiry.
7. The configured Proof Provider produces and verifies a bound receipt.
8. Verified intents enter the Layer 2 batch-auction lifecycle.
9. Compatible opposing quantities are matched; residual net exposure becomes a durable job.
10. A Mock Router executes deterministic slices with simulated funds and records receipts for audit.

Matching is not execution, and the prototype settlement record is not real on-chain delivery.

## 13. Technical Architecture

**Control plane:** Python, FastAPI, LangGraph, Pydantic and a persistent state machine manage tasks, budgets, planning, approval, checkpoints and recovery.

**Agent plane:** Versioned Agent manifests, a Tool Registry and typed artifacts isolate Research, Quant, Risk and Supervisor responsibilities.

**Verification plane:** Poseidon v2 creates an application-layer Witness commitment. A provider-neutral interface supports Fixture, Mock and isolated EZKL providers. The current EZKL circuit proves execution of a Bollinger-band model with public inputs and outputs; it does not prove an LLM or the whole Agent decision is correct.

**Matching and lifecycle plane:** A CoW-style batch auction calculates a single prototype clearing price, allocates internal fills, persists verified intents and atomically creates a residual execution job.

**Execution plane:** A durable worker plans slices, handles leases and retries, and calls a content-idempotent Mock Router using simulated funds.

**Operator plane:** React, TypeScript and Vite provide a backend-connected task, approval, event, evaluation and ZK-boundary console.

**Storage and evaluation:** SQLite and SQLAlchemy support the current single-host MVP. A versioned synthetic dataset and deterministic fault framework provide architecture-level evaluation.

## 14. Technologies Used

- Python, FastAPI, Pydantic, SQLAlchemy and Alembic
- LangGraph for bounded graph execution and checkpoints
- React, TypeScript and Vite
- Polars for batch-auction calculations
- PyTorch and ONNX for the current Bollinger model
- EZKL 23.0.5 in an isolated, pinned native worker path
- Poseidon v2 for application-level Witness commitments
- Pytest and Vitest for backend and frontend verification
- SQLite for the current isolated demo and single-host lifecycle
- Docker Compose configuration for the offline demo; container runtime verification is not yet claimed

## 15. Current Progress

The current prototype includes the agent protocol, bounded runtime, Risk and human-approval gates, proof-provider interface, persistent intent and settlement lifecycle, batch matching, Mock Router worker, operator console and offline evaluation tooling.

Five reproducible offline scenarios cover approval, conflict correction, prompt-injection permission denial, restart recovery and two-principal netting. A separately pinned real-EZKL environment previously completed setup, prove and verify tests; it was not rerun in Stage 1. The repository also contains a 48-case synthetic architecture benchmark with development and heldout splits.

All current execution uses simulated funds and a Mock Router. The P0 demo now provides a tested two-principal same-batch flow and disclosure UI. It does not provide live Web3 settlement, private circuit inputs or production identity infrastructure.

## 16. Innovation

CipherMesh does not treat “AI Agent” as permission to execute. Its central design separates what an Agent recommends from what the system authorizes. It combines minimal structured disclosure, private role ownership, exact-plan human approval, proof-bound intent registration, internal netting and recoverable execution records in one inspectable lifecycle.

The project also makes an explicit architectural trade-off: dynamic multi-agent coordination is useful for conflict, isolation and recovery, but a fixed workflow may be better for simple deterministic tasks. That makes the system a practical control architecture rather than a claim that more agents are always more intelligent.

## 17. Real-World Impact

If developed into regulated infrastructure, this pattern could help treasury, trading and operations teams coordinate automated intents while exposing less unrestricted strategy context and keeping humans responsible for high-impact actions. Internal matching may reduce unnecessary gross external flow when compatible intents exist. Persistent traces can improve incident review and reconciliation.

The current prototype does not quantify fee savings, market-impact reduction or profitability. Those outcomes require realistic venue integration, customer data, compliance review and controlled pilots.

## 18. Track Relevance

CipherMesh directly addresses agentic workflows and an end-user financial-infrastructure need. It shows how specialized AI-agent roles can operate under constrained tools, risk policy and human governance, and how approved outputs can become proof-bound intents suitable for future programmable settlement.

Its Web3 direction is a controlled pre-execution and audit layer for autonomous systems, not a token or another DEX. Live on-chain settlement is planned future integration and is not presented as complete.

## 19. Existing Work Disclosure

CipherMesh builds on a substantial pre-existing research and engineering foundation. Before the InnovateX 2026 submission effort, the repository already contained the core agent protocol, dynamic runtime, HITL approval, proof-provider abstraction, matching and simulated execution lifecycle, recovery mechanisms, evaluation framework and real-EZKL isolation work. The Git history records tagged milestones for these components in July 2026.

For InnovateX 2026, P0 turned that foundation into a focused product demonstration: a reproducible two-principal same-batch flow, resource-bound approvals, exact gross/match/net accounting, residual-only simulated execution, disclosure and authorization views, focused safety tests and hackathon-specific presentation material. Sponsor integration, testnet settlement, private-circuit work, full RBAC and production infrastructure were not implemented and remain future work.

## 20. Hackathon Development Plan

**Status update, 11 August 2026:** the multi-party coordination, same-batch
netting, gross/match/net UI, disclosure UI, offline CLI and safety-path tests
described above are Implemented/Tested. Sponsor or testnet settlement remains
Proposed and outside P0.

- Package a two-party scenario with independently approved compatible intents.
- Visualize gross intentions, internal matched quantity and residual net exposure.
- Add a clear “who can see what” disclosure view.
- Produce a concise success trace and a failure trace for expired/tampered approval or invalid proof.
- Validate the demo in a clean offline environment and document exact reproduction steps.
- Keep any sponsor/testnet settlement adapter as proposed P1/P2 work outside Stage 1.

The first five P0 items are Implemented/Tested in the 11 August 2026 working tree. The testnet/sponsor item remains Proposed and requires a separate decision.

## 21. Sponsor Tools / APIs / Infrastructure

**No sponsor integration was implemented or claimed in Stage 1.** The team owner must confirm this statement before submission. Do not list a sponsor merely for visibility.

## 22. Repository / Prototype / Supporting Material

- **GitHub repository:** `[USER REQUIRED: public or judge-accessible URL]`
- **Live prototype:** `[USER REQUIRED: URL or “Not currently public”]`
- **Demo video:** `[USER REQUIRED: URL]`
- **Pitch deck:** `[USER REQUIRED: URL]`
- **Architecture diagram / screenshots:** `[USER REQUIRED: URL]`
- **Reproduction instructions:** `[USER REQUIRED: URL or repository path]`

## Final submission disclaimer

CipherMesh is a research and engineering prototype. It does not provide financial advice, custody, live trading, guaranteed privacy, profitability, production security or completed on-chain settlement.
