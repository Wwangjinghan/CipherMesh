# CipherMesh Pitch Deck Copy

Ten-slide English deck for a three- to five-minute Stage 1 pitch. Replace placeholders and remove speaker notes from the submitted visual deck if space is limited.

## Verified InnovateX P0 demo evidence (11 August 2026)

Agent A BUY 100 and Agent B SELL 80 are approved by different demo principals,
matched in one shared batch for 80, and reduced to one simulated residual BUY
20 job. Use the Batch & Netting screen and Privacy & Disclosure screen as the
live visuals. Do not call the matching private or the execution on-chain.

## Slide 1 — CipherMesh

**Core message:** Autonomous financial agents need a coordination and authorization layer before they need more execution power.

- Privacy-aware coordination and netting for autonomous financial agents
- Coordinate financial agents without exposing everything they know.
- Specialized agents, private risk ownership and exact-plan human approval
- Proof-bound intents, internal netting and auditable simulated execution
- Track 2 — Web3 Applications, AI Agents and Real-World Use Cases

**Recommended visual:** The CipherMesh name above a simple line: Agents → Control Mesh → Net Exposure → External Settlement.

**Speaker notes:** “CipherMesh is not another trading bot or DEX. It is a prototype control layer between independent financial-agent decisions and external execution. It asks what must be verified, approved, netted and recorded before an automated action can affect capital.”

**Judging alignment:** Track Relevance; Innovation; Demo and Presentation.

## Slide 2 — The Problem: Coordination Reveals Too Much

**Core message:** Agents can generate compatible actions, but unrestricted sharing and direct execution create information and authority risks.

- Research, strategy, positions and risk limits may belong to different owners.
- A recommendation does not automatically authorize a transaction.
- Sending every gross intent externally can reveal more flow than necessary.
- Prompt failures, stale approvals and retries can create unsafe or duplicate effects.

**Recommended visual:** Two organizations, each with a locked “private context” box, sending only a small structured intent toward a shared coordination layer.

**Speaker notes:** “The real problem is not whether an Agent can produce BUY or SELL. It is whether multiple agents can coordinate without pooling all of their sensitive context, and whether a proposed action can cross risk, human and replay boundaries safely.”

**Judging alignment:** Real-World Impact; Track Relevance.

## Slide 3 — Why Existing Approaches Fall Short

**Core message:** Execution venues and monolithic agents solve different problems from controlled multi-party coordination.

- A DEX provides liquidity and execution, not private role separation or exact-plan approval.
- A direct Agent-to-exchange path gives each Agent a powerful side-effect boundary.
- A shared monolithic Agent widens context exposure and concentrates permissions.
- A traditional dark pool is regulated market infrastructure, not a programmable agent-control layer.

**Recommended visual:** Four columns—DEX, Direct Agent, Single Shared Agent, Dark Pool—with one missing-control icon under each; CipherMesh shown as the pre-execution layer, not a replacement venue.

**Speaker notes:** “CipherMesh does not replace a DEX or claim to recreate a dark pool. It coordinates and reduces validated intents before an external venue, while retaining separate owners for analysis, risk and authorization.”

**Judging alignment:** Innovation; Real-World Impact.

## Slide 4 — The CipherMesh Solution

**Core message:** Exchange minimal structured artifacts, enforce external gates and route only authorized residual exposure.

- Distinct Research, Quant, Risk and Supervisor roles
- Tool access = role permission ∩ task scope
- Risk capsule binds side, quantity, slippage, policy version and expiry
- Human approval binds the exact proposal version and supporting digests
- Compatible verified intents are matched; only the residual becomes an execution job

**Recommended visual:** Five-stage flow: Analyze → Constrain → Approve → Match/Net → Simulate/Record.

**Speaker notes:** “The system does not ask every role to reveal everything. It moves structured, bounded artifacts between stages. Risk and human approval remain external gates, and matching occurs only after an intent is authorized and proof-verified.”

**Judging alignment:** Technical Quality; Innovation.

## Slide 5 — End-to-End User Story

**Core message:** Two independently governed intents can become one smaller external exposure.

- Treasury A's Agent proposes buying 100 BTC under an approved fixture limit.
- Treasury B's Agent proposes selling 80 BTC under its own constraints.
- Each proposal passes independent Risk and human approval.
- CipherMesh matches 80 BTC internally under the prototype batch rule.
- Only the residual BUY 20 becomes a simulated Mock Router job.

**Recommended visual:** `BUY 100 + SELL 80 → INTERNAL MATCH 80 → NET BUY 20` with approval shields on both inputs.

**Speaker notes:** “This P0 flow is implemented and tested in simulation. Two independently governed demo Agents receive separate resource-bound approvals, enter one shared batch and reduce gross opposing intents to one residual Mock Router job. It is not private matching or on-chain settlement.”

**Judging alignment:** Demo and Presentation; Real-World Impact.

## Slide 6 — System Architecture

**Core message:** Clear planes separate decision, verification, matching and effects.

- **Control:** bounded Supervisor, budgets, state machine, checkpoints and HITL
- **Agents:** manifests, Tool Registry and typed artifacts
- **Verification:** Fixture Proof or isolated EZKL provider
- **Matching:** call auction, internal fills and residual net exposure
- **Execution/Audit:** durable jobs, Mock Router receipts and trace queries

**Recommended visual:** A horizontal architecture with five labeled planes. Use solid outlines for current components and a dashed “future on-chain settlement adapter” after Mock Router.

**Speaker notes:** “The separation matters financially: intent generation is not authorization; matching is not execution; and our prototype settlement record is not real asset delivery. Each boundary has its own validation and audit data.”

**Judging alignment:** Technical Quality.

## Slide 7 — Privacy, Safety and Human Control

**Core message:** The prototype minimizes disclosure and fails closed, while stating exactly what it does not protect.

- Risk retains restricted policy context and emits only a bounded decision capsule.
- Unauthorized tool calls are denied and audited without raw secret arguments.
- Rejected, expired, stale or tampered approvals produce no downstream action.
- Proof failure, replay conflict and duplicate resume fail closed.
- Chain-of-Thought, Witness plaintext and proof bodies are excluded from operator views.

**Recommended visual:** Three shields labeled Permission, Risk/HITL and Replay/Recovery surrounding a minimal artifact envelope.

**Speaker notes:** “Current EZKL inputs and outputs are public. Poseidon v2 is an application-layer Witness commitment, not a constraint inside the present circuit. We therefore call CipherMesh privacy-aware, not a complete private-transaction system.”

**Judging alignment:** Technical Quality; Innovation.

## Slide 8 — Current Prototype and Evidence

**Core message:** The foundation is working and testable, with explicit simulation boundaries.

- Backend-connected React operator console and FastAPI runtime
- Reproducible approval, conflict, permission-denial and recovery scenarios
- Tested batch matching, residual-job creation and replay/idempotency boundaries
- A 48-case synthetic architecture benchmark with fixed, single and multi-agent baselines
- An isolated real-EZKL path tested in one pinned native environment

**Recommended visual:** Four small screenshots or panels: Task Timeline, Approval, Batch Net Exposure and ZK Boundary. Add a visible footer: “Simulated funds · Mock Router · no live settlement.”

**Speaker notes:** “The benchmark tests control architecture, not profitability. The real-EZKL result proves the specified Bollinger circuit path in a pinned environment; it does not prove the whole Agent is correct or hide the current public price inputs.”

**Judging alignment:** Technical Quality; Demo and Presentation.

## Slide 9 — Impact and Hackathon Roadmap

**Core message:** The near-term opportunity is safer agent coordination; live settlement requires deliberate future work.

- Potential value: less unnecessary gross flow, clearer authorization and better incident reconstruction
- Hackathon P0: a tested two-party same-batch demo and disclosure map
- Implemented/Tested: success path plus rejection, expiry, tamper and permission negative controls
- Optional future: narrowly scoped testnet settlement adapter after safety review
- Longer term: private circuit inputs, circuit-level commitment binding, RBAC and distributed storage

**Recommended visual:** Three horizons—Hackathon, Pilot Research, Production Research—with no dates unless confirmed.

**Speaker notes:** “We do not claim fee savings, market-impact reduction or commercial readiness yet. Those require customer data, venue integration, regulatory review and controlled pilots.”

**Judging alignment:** Real-World Impact; Feasibility; Innovation.

## Slide 10 — Team and Closing

**Core message:** CipherMesh makes autonomous finance accountable before it makes it faster.

- **`[USER REQUIRED: TEAM MEMBER — ROLE — AFFILIATION]`**
- **`[USER REQUIRED: TEAM MEMBER — ROLE — AFFILIATION]`**
- Pre-existing foundation disclosed; hackathon work tracked separately
- Seeking feedback on the first regulated-use-case hypothesis and testnet integration path

**Closing line:** **Let agents coordinate—but keep risk, authority and execution accountable.**

**Recommended visual:** Team details beside a final `Gross Intents → Controlled Mesh → Net Authorized Outcome` diagram.

**Speaker notes:** “CipherMesh builds on prior engineering work. At InnovateX, our goal is to turn it into a focused, transparent product demonstration rather than pretend the entire system was created during the event.”

**Judging alignment:** Demo and Presentation; Track Relevance; Integrity of submission.
