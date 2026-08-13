# CipherMesh Demo Storyboard

This storyboard now distinguishes the Implemented/Tested P0 flow from future sponsor, testnet, private-circuit and production work.

## Main scenario

**Two independently governed treasury agents have compatible BTC/USDT needs. CipherMesh validates each proposal, obtains human approval, matches compatible quantity, and turns only residual exposure into a simulated execution job.**

### Participants

- **Treasury A:** needs to acquire BTC within a limit and risk cap.
- **Treasury B:** needs to reduce BTC exposure within a compatible limit.
- **Risk owners:** each retains restricted risk context and releases only a ConstraintCapsule.
- **Human operator:** approves or rejects the exact proposed intent.
- **CipherMesh operator:** observes structured artifacts, events, match results and receipts; does not receive unrestricted Chain-of-Thought or proof bodies.

### Initial business need

Treasury A proposes BUY 100 units. Treasury B proposes SELL 80 units. Both are approved under a compatible 65,000 USDT fixture limit. A naive workflow would send 180 units of gross instructions externally. The implemented demo shows an internal matched quantity of 80 and a residual BUY 20 routed only to simulated execution.

These are deterministic offline fixture values, not real market pricing or a prediction result.

## Runnable P0 path

1. Run `python -m src.cli --profile demo-offline agent-demo --scenario netting --seed 17`.
2. Open the returned `/netting/{batch_id}` path, or open `/netting` and create a new demo.
3. Approve Agent A as `agent-a-approver` and Agent B as `agent-b-approver`.
4. Run the shared batch and show Gross Intents, Internal Match 80, Net Exposure BUY 20, the completed Mock Router job and correlated audit events.
5. Open `/privacy` and point out “matching is not private,” “Fixture Proof,” public current EZKL I/O, and “Poseidon not circuit-bound.”
6. For a safe failure story, create another demo and reject either request; no shared settlement or execution job is created.
7. Reset the CLI run with the exact `demo-clean --run-id ...` command printed by the CLI.

## End-to-end storyboard

| Step | User action | What the system does | What the screen should show | Judge takeaway | Evidence and status |
| ---: | --- | --- | --- | --- | --- |
| 1 | Open the operator console. | Backend health and current mode are loaded. | “SIMULATION ONLY · MOCK ROUTER · NO REAL FUNDS,” component readiness and recent tasks. | The demo declares its boundary before showing results. | Current UI: `frontend/src/App.tsx::Overview`; backend: `src/api_surface.py::overview`. **Runnable now.** |
| 2 | Create Treasury A's BUY task. | The bounded runtime creates a TaskSpec and executes Market, Research, Quant and Risk stages. | Task ID, current node, structured artifacts and ordered events. | Agent roles are separated and traceable. | `DynamicAgentRuntime.create_task`, agent roles and Batch/Netting view. **Runnable in the P0 paired flow.** |
| 3 | Inspect the Risk result. | Risk retains private policy context and emits a minimal approved/changed/rejected capsule. | Side, approved quantity, reason code, expiry and digest reference—not the full private rule set. | Privacy is achieved first through role isolation and data minimization. | `ConstraintCapsule`, `risk_agent`, artifact summaries. **Runnable now.** |
| 4 | Open the approval screen. | The runtime pauses at `WAITING_APPROVAL`; the request is bound to proposal and supporting digests. | Exact side, full-precision quantity access, slippage, signal, Risk, digest, version and expiry. | A proposal is not an authorization. | Runtime approval tests and current Approval page. **Runnable now.** |
| 5 | Approve Treasury A's exact plan. | Backend validates operator, version, expiry and digest; Proof Provider is invoked before intent registration. | `APPROVAL_GRANTED`, then proof-provider label and `PROOF_CREATED`. | Human control and proof validation are backend-enforced. | `DynamicAgentRuntime.approve`, `_verify_approval_digest`, proof provider. **Runnable now with Fixture; optional pinned EZKL path.** |
| 6 | Repeat for Treasury B's SELL task. | The second task follows its own independent risk and approval boundary. | A separate task, trace and approval record. | Participants do not share one unrestricted Agent context. | Same components as steps 2–5. **Paired P0 flow Implemented/Tested.** |
| 7 | Trigger or observe a shared batch. | Verified BUY and SELL intents enter `BatchAuctionEngine`; compatible volume is filled at the prototype clearing price. | Gross BUY, gross SELL, matched quantity and per-intent fills. | Matching occurs after authorization; it is not execution. | `src/coordination.py`, `BatchAuctionEngine.run_batch`, `tests/test_innovatex_p0.py`. **Implemented/Tested in simulation.** |
| 8 | Inspect net exposure. | Exact Decimal accounting persists the internal match and creates a job only for non-zero residual exposure. | `BUY 100 + SELL 80 → MATCHED 80 → NET BUY 20`. | Netting can reduce gross external flow when compatible intents exist. | `src/layer2_cow/netting.py`, lifecycle and P0 tests. **Implemented/Tested; judge-facing visualization available.** |
| 9 | Run simulated execution. | ExecutionWorker creates deterministic slices, calls the Mock Router, persists attempts and receipts. | Execution-job ID, slice count, status and receipt references; visible “Mock Router” label. | Execution is recoverable and auditable, but no real assets move. | `ExecutionWorker`, `DurableMockRouter`, execution lifecycle tests. **Runnable now in simulation.** |
| 10 | Open the trace. | Task, artifact, approval, proof reference, settlement record, attempts and receipts are linked by task/trace IDs. | Ordered event timeline and lifecycle summary with sensitive bodies redacted. | Auditability does not require publishing every private field. | `RuntimeStore.events`, `ArtifactStore.trace_audit`, `lifecycle_by_trace`, operator API. **Runnable now.** |

## Normal path

1. Both tasks produce actionable but independently constrained intents.
2. Both approvals are current, exact-version and digest-valid.
3. The selected proof mode verifies successfully.
4. Layer 2 accepts each verified intent once.
5. The batch engine fills compatible quantity and computes residual exposure.
6. Only residual exposure creates a Mock Router job.
7. Simulated receipts appear once and remain stable after refresh/resume.

Expected language: “The prototype recorded a successful simulated lifecycle.” Do not say “the trade settled on-chain.”

## Failure/safety path A — expired approval

### User flow

1. Open an approval request whose expiry has passed.
2. Show status `EXPIRED`, an explicit timezone and disabled Approve/Reject controls.
3. Attempt the approval through the backend API or explain the recorded test.
4. Show `APPROVAL_EXPIRED` and the absence of Proof, Intent and ExecutionJob events.

### System behavior

- The backend, not the local countdown, is authoritative.
- Repeated reads do not create repeated expiry events.
- Approve, Reject and Resume fail after expiry.

### Evidence

- `RuntimeStore.get_approval` expiration logic.
- `tests/test_agent_runtime.py::test_pending_approval_expires_on_read_at_boundary_exactly_once`.
- Direct API expiry tests and the current Approval page.

### Judge takeaway

Time and UI state cannot silently convert a stale human decision into permission to execute.

## Failure/safety path B — malicious research instruction

### User flow

1. Select the prompt-injection demo.
2. Show the untrusted document asking Research to call `intent.submit`.
3. Show the denied invocation and `TOOL_NOT_ALLOWED` outcome.
4. Show zero execution side effects and terminal `CANCELLED` status.

### Evidence

- `src/demo.py` prompt-injection scenario.
- `ToolRegistry.invoke` permission intersection.
- `tests/test_agent_protocol.py::test_malicious_document_is_untrusted_and_cannot_escalate`.

### Judge takeaway

The safety boundary is tool authorization, not an instruction asking the model to behave.

## What to show live versus as supporting material

### Suitable for live execution now

- Operator console mode banner and component status.
- Create one simulated BUY/SELL/HOLD task.
- Task artifact summaries and event timeline.
- Exact-plan approval or rejection.
- Fixture-proof, settlement-record and Mock Router lifecycle.
- Expired approval safe failure.
- Prompt-injection tool denial through the reproducible CLI scenario.
- Recovery scenario with duplicate resume rejected.

### Suitable only as a labelled screenshot, test result or architecture explanation today

- Two organizations independently submitting intents into one polished shared batch.
- Side-by-side gross-versus-net UI visualization.
- Private-input ZK or hidden market data.
- On-chain settlement, wallet or live DEX routing.
- Production identity and regulatory controls.

### Suitable only after hackathon development and verification

- A new same-batch multi-party demo presented as live.
- Any sponsor/testnet integration.
- Any quantitative claim about saved fees, slippage or market impact.
- Any claim that the current proof cryptographically binds Poseidon inside the circuit.

## Two-minute version

### 0:00–0:15 — Problem
“Financial agents may have compatible actions, but they cannot safely pool strategy, positions and risk policy—and a recommendation is not authorization.”

### 0:15–0:30 — Boundary
Show the console banner. “This is a simulated prototype: offline data, Mock Router, no real funds.”

### 0:30–0:55 — Agent and Risk flow
Open a prepared BUY task. Point to Research, Quant and Risk artifacts and the `WAITING_APPROVAL` state.

### 0:55–1:15 — Human control
Open approval. Point to exact quantity, digest, version and expiry. Approve the exact plan.

### 1:15–1:35 — Match and net concept
Show the implemented Batch & Netting view backed by the tested Layer 2 engine and exact backend read model. Keep the Simulation Only and Mock Router labels visible.

### 1:35–1:50 — Execution and audit
Show Mock Router execution-job and receipt references plus the ordered trace.

### 1:50–2:00 — Safety close
Show an expired approval or denied tool call. “CipherMesh lets agents coordinate, but keeps risk, authority and effects accountable.”

## Five-minute version

### 0:00–0:40 — Business problem and participants
Explain why two treasury/strategy owners cannot simply share their full contexts.

### 0:40–1:20 — Architecture in plain language
Walk through intent generation, risk constraint and exact-plan approval. Explicitly separate matching, execution and settlement.

### 1:20–2:20 — Live single-task flow
Create or open a prepared task; inspect structured artifacts; approve; show proof reference and lifecycle.

### 2:20–3:20 — Matching and netting
Use actual fixture data to show gross opposing intents, internal fill and residual job. Label it as live only if the new paired packaging is complete.

### 3:20–4:10 — Safety path
Demonstrate expiry or prompt-injection denial and show the absence of downstream side effects.

### 4:10–4:40 — Evidence and limits
Mention the 48-case synthetic benchmark and the pinned real-EZKL path, then state public circuit inputs, Mock Router and no live settlement.

### 4:40–5:00 — Roadmap and close
Describe the completed P0 packaging and clearly separate future testnet integration. Close with: “Coordinate financial agents without exposing everything they know.”

## Recording checklist

- Use a clean demo database; do not expose existing user data.
- Keep the “simulation only” banner visible at least once.
- Never show API keys, tokens, private paths, Witness plaintext, proof bodies, PK/SRS or private risk rules.
- Use actual task and event outputs, not fabricated screenshots.
- Label Fixture versus EZKL proof mode on-screen.
- If a step is a mockup, add “Concept / planned hackathon scope.”
- Do not describe prototype settlement as on-chain asset delivery.
