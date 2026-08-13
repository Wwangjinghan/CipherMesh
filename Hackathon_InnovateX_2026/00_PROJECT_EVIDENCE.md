# CipherMesh Project Evidence

Internal fact-checking document for NTU InnovateX Hackathon 2026. This is not submission copy.

## Review scope and evidence hierarchy

- Source reviewed: the current local CipherMesh working tree at `F:\CipherMesh`.
- Current committed baseline: `8ba44c2`, tagged `real-zk-worker-v1`.
- The Git history shows seven tagged engineering milestones dated 27–29 July 2026.
- The working tree also contains uncommitted engineering and frontend material. Claims based only on those files are identified as current-working-tree evidence, not as a released version.
- Evidence priority: current executable code and tests; machine-readable outputs; current architecture/security documentation; older reports last.
- The InnovateX P0 working tree was reverified on 13 August 2026: 379 tests collected; 378 non-EZKL tests passed with one real-EZKL test deselected; 13 P0-specific backend tests passed; 36 frontend tests passed; and two isolated deterministic netting CLI runs completed using Fixture Proof and Mock Router.

## InnovateX P0 implementation evidence (11 August 2026)

| Capability | Status | Evidence | Boundary |
| --- | --- | --- | --- |
| Two independent principals and resource-bound approvers | Implemented/Tested | `src/coordination.py`, `src/agent_runtime/store.py`, `tests/test_innovatex_p0.py` | Demo identity boundary; not complete RBAC. |
| Shared BUY 100 / SELL 80 batch | Implemented/Tested | `python -m src.cli --profile demo-offline agent-demo --scenario netting --seed 17` | Offline deterministic fixture. |
| Internal match 80; residual BUY 20 | Implemented/Tested | `src/layer2_cow/netting.py`; CLI and service/API tests | Decimal backend accounting; application-level matching. |
| Residual-only execution | Implemented in simulation/Tested | One durable Mock Router `ExecutionJob` for BUY 20 | No real funds, network Router or on-chain settlement. |
| Batch/netting operator view | Implemented/Tested | `frontend/src/App.tsx`; 36 Vitest tests; 22/22 owner-reported manual browser checks | Browser and CLI acceptance completed 13 August 2026. |
| Privacy & Disclosure view and matrix | Implemented/Tested | `/api/privacy/disclosure`, `docs/PRIVACY_DISCLOSURE_MATRIX.md` | Matching is not private; Poseidon is not circuit-bound. |

The P0 database migration head is `0002_innovatex_p0`. The existing demo
database was backed up and upgraded without deleting its two tasks or two
approval requests.

## Project fact summary

CipherMesh is a research and engineering prototype for bounded coordination among specialized financial-agent roles. Its active runtime separates Research, Quant, Risk and Supervisor responsibilities; constrains tool use; emits structured artifacts; pauses actionable tasks for versioned human approval; binds approved intents to proof receipts; persists verified intents; computes batch matches and residual net exposure; and records a simulated execution lifecycle.

The default reproducible environment is offline and non-custodial: local research data, Fixture Proof, SQLite, Mock Router and simulated funds. A separately isolated real-EZKL path has recorded setup/prove/verify results, but the circuit has public inputs and outputs, and the application-level Poseidon v2 commitment is not constrained inside the current circuit. There is no demonstrated live-funds, live-router or on-chain settlement deployment.

## Claim–Evidence Matrix

| Claim | Status | Evidence | Allowed wording | Risk/qualification |
| --- | --- | --- | --- | --- |
| CipherMesh has heterogeneous Research, Quant, Risk and Supervisor roles. | Implemented | `src/agent_protocol/roles.py`: `manifests`, role functions; `tests/test_agent_protocol.py::test_agent_manifests_are_heterogeneous` | “CipherMesh separates research, quantitative analysis, risk policy and supervision into distinct roles.” | The default research path is offline and deterministic; do not imply every role is powered by an online LLM. |
| Agent permissions are restricted by both manifest and task scope. | Tested | `src/agent_protocol/registry.py`: `ToolRegistry.invoke`; `tests/test_agent_protocol.py::test_manifest_permission_is_intersected_with_task_scope` | “Effective tool access is the intersection of role permissions and task scope.” | This is application-enforced authorization, not a decentralized capability system. |
| Research cannot submit an execution intent. | Tested | `tests/test_agent_protocol.py::test_research_agent_can_search_but_cannot_submit_intent`; `src/demo.py` prompt-injection scenario | “A Research Agent is denied when it attempts to call the intent-submission tool.” | Demonstrated against the local Tool Registry; not a universal prompt-injection guarantee. |
| The runtime uses a bounded dynamic supervisor. | Implemented | `src/agent_runtime/runtime.py`: `DynamicAgentRuntime`; `src/agent_runtime/planner.py`: `DeterministicSupervisorPlanner`; `src/agent_runtime/state.py`: `SupervisorAction` | “A bounded supervisor selects only validated actions and enforces step, tool, token and replan limits.” | The core offline planner is deterministic. Broad online-LLM planner interoperability has not been accepted. |
| Structured artifacts carry lineage, integrity metadata and disclosure fields. | Implemented | `src/agent_protocol/artifacts.py`: `FederatedArtifact`; `src/agent_protocol/store.py`: `ArtifactStore`; `docs/AGENT_PROTOCOL.md` | “Agents exchange typed, traceable artifacts rather than unrestricted conversational state.” | Artifact SHA-256 digests provide integrity, not publisher identity or digital signatures. |
| Chain-of-Thought is excluded from persisted artifacts. | Tested | `src/agent_protocol/common.py`: `contains_forbidden_reasoning`; `tests/test_agent_protocol.py::test_payload_rejects_chain_of_thought`; `tests/test_agent_runtime.py::test_state_round_trip_and_sensitive_runtime_objects_are_absent` | “The artifact and runtime schemas reject persisted Chain-of-Thought fields.” | Do not claim this proves no hidden reasoning can ever leak through arbitrary third-party systems. |
| Risk policy emits a bounded ConstraintCapsule. | Implemented | `src/agent_protocol/constraints.py`: `ConstraintCapsule`; `src/agent_protocol/roles.py`: `risk_agent` | “Risk decisions produce a minimal capsule that binds side, quantity, slippage, policy version and expiry.” | The capsule is application data with an integrity digest, not a ZK proof or digital signature. |
| Actionable BUY/SELL tasks require human approval. | Tested | `src/agent_runtime/models.py`: `ApprovalRequest`; `src/agent_runtime/runtime.py`: approval flow; `tests/test_agent_runtime.py::test_buy_sell_pause_at_persisted_approval` | “Actionable tasks pause at a persistent human-approval gate.” | Current operator authentication is a narrow prototype boundary, not full OAuth/RBAC. |
| Approval is bound to the exact proposed action. | Tested | `src/agent_runtime/runtime.py`: `_approval_digest`, `_verify_approval_digest`; `tests/test_agent_runtime.py::test_approval_digest_binds_exact_plan_and_all_security_digests` | “Approval is versioned, expiring and digest-bound to the reviewed proposal and its supporting artifacts.” | The digest is not a human digital signature. |
| Rejected, expired or stale approvals cannot proceed. | Tested | `tests/test_agent_runtime.py`: rejection, expiry, concurrency, stale-version and digest tests; `docs/RUNTIME_AND_HITL.md` | “Rejected, expired, stale or conflicting approval decisions fail closed.” | Scope is the tested single-host application lifecycle. |
| Runtime state, events, checkpoints and node journals are persistent. | Implemented | `src/agent_runtime/store.py`: `RuntimeStore`, checkpoint and journal rows; `tests/test_agent_runtime.py::test_checkpoint_and_journal_are_persistent_and_queryable` | “The runtime persists checkpoints, node journals, events and budgets for recovery and audit.” | SQLite is a single-host MVP store, not distributed consensus or durable cross-region infrastructure. |
| Resume avoids duplicate proof, intent and execution side effects in tested flows. | Tested | `tests/test_agent_runtime.py::test_post_approval_restart_does_not_duplicate_proof_or_intent`; `test_terminal_resume_has_no_duplicate_execution_side_effects` | “Tested restart paths reuse completed boundaries and reject duplicate terminal resumes.” | Do not claim universal exactly-once delivery across external systems. |
| CipherMesh has Proof Provider abstractions for Fixture, Mock and EZKL. | Implemented | `src/privacy/proof_provider.py`: `FixtureProofProvider`, `MockProofProvider`, `EZKLProofProvider` | “A provider-neutral proof boundary supports deterministic fixtures and an optional isolated EZKL path.” | Fixture/Mock evidence is not cryptographic proof. |
| Real EZKL setup, prove and verify have completed in a pinned native environment. | Tested | `tests/integration/test_ezkl_real.py::test_real_ezkl_worker_setup_prove_verify_stability`; `EZKL_COMPATIBILITY_REPORT.md`; `experiments/ezkl/results/stability_summary.json`; tag `real-zk-worker-v1` | “A pinned Windows/Python/EZKL environment completed isolated setup, prove and verify tests.” | Do not generalize to other OS versions, production load, GPUs or container deployments. |
| The current EZKL circuit hides raw prices. | Unsupported | `ZK_THREAT_MODEL.md`; `docs/LIMITATIONS.md`; current settings documented as public input/output | Do not use this claim. Say: “Current circuit inputs and outputs are public.” | Calling the current circuit privacy-preserving would be misleading. |
| Poseidon v2 is enforced inside the current EZKL circuit. | Unsupported | `ZK_THREAT_MODEL.md`; `EZKL_COMPATIBILITY_REPORT.md` | Do not use this claim. Say: “Poseidon v2 provides an application-layer Witness commitment.” | The current circuit does not compute or constrain that commitment. |
| The ZK proof proves an Agent or LLM decision is correct. | Unsupported | `ZK_THREAT_MODEL.md`; `README.md` | Do not use this claim. Say: “EZKL proves execution of the specified Bollinger circuit.” | Research quality, risk-policy correctness and human judgment are outside the proof statement. |
| Verified intents are persisted with replay boundaries. | Tested | `src/layer2_cow/lifecycle.py`: `register_verified_intent`, `inspect_intent_replay`; `tests/test_execution_lifecycle.py` replay and concurrency tests | “Proof-verified intents are registered durably with task/order, proof-digest and nonce replay checks.” | Application-level database enforcement; not on-chain finality. |
| The system performs batch matching at a single clearing price. | Implemented | `src/layer2_cow/engine.py`: `BatchAuctionEngine.calculate_clearing_price`, `run_batch`; `tests/test_full_loop.py` and `tests/integration/test_cipher_mesh_e2e.py` | “A call-auction engine computes a volume-maximizing clearing price and allocates fills.” | The market model is a prototype; no claims about venue-quality price discovery or regulatory status. |
| Compatible BUY and SELL intents can be internally matched. | Tested | `BatchAuctionEngine`; `tests/test_full_loop.py::test_full_loop_matched_volume`, `test_full_loop_volume_conservation` | “Controlled tests show compatible intents can be matched internally before residual routing.” | The current packaged UI demo does not yet present a polished multi-party same-batch story. |
| Residual exposure is netted and converted into an execution job. | Tested | `src/layer2_cow/engine.py`: `_net_exposure`; `src/layer2_cow/lifecycle.py`: `persist_batch_and_execution_jobs`; `tests/test_execution_lifecycle.py::test_zero_exposure_creates_no_job_and_partial_creates_one` | “Only non-zero residual exposure creates a downstream execution job in the prototype lifecycle.” | Net exposure is calculated in simulation and does not itself execute or settle assets. |
| Settlement and execution-job creation are atomic. | Tested | `persist_batch_and_execution_jobs`; `tests/test_execution_lifecycle.py::test_settlement_job_is_idempotent_and_atomic` | “The prototype commits batch settlement records and residual execution jobs in one database transaction.” | This is a transactional outbox pattern in SQLite, not atomic cross-chain settlement. |
| The execution worker handles retries, leases and idempotent mock routing. | Tested | `src/layer3_stealth/worker.py`: `ExecutionWorker`, `DurableMockRouter`; lifecycle worker tests | “A durable worker slices residual exposure and records retries, dead-letter outcomes and idempotent Mock Router receipts.” | Active execution is simulated; do not present legacy live-router adapters as enabled. |
| CipherMesh executes real funds or routes to a live exchange/DEX. | Unsupported | `config/profiles/*.env`; `src/config.py`; `docs/LIMITATIONS.md`; `src/layer3_stealth/worker.py::validate_execution_environment` | Do not use this claim. Say: “All current execution uses simulated funds and a Mock Router.” | No custody, wallet connection, live RPC or real settlement is demonstrated. |
| CipherMesh completes real on-chain settlement. | Unsupported | `docs/LIMITATIONS.md`; `ZK_THREAT_MODEL.md` | Do not use this claim. Say: “External/on-chain settlement integration is future work.” | Database settlement records are a prototype lifecycle, not asset delivery. |
| The frontend is a real backend-connected operator console. | Implemented | `frontend/src/App.tsx`, `frontend/src/api.ts`, `src/api_surface.py`; `TEST_REPORT.md` | “A React/Vite operator console creates simulated tasks, shows timelines, supports approval and exposes evaluation/ZK limitations.” | Browser E2E and container runtime were marked not verified in the latest engineering report. |
| The project has reproducible offline demo scenarios. | Tested | `src/demo.py`: approval, conflict, prompt-injection, recovery; `docs/DEMO.md`; `tests/test_engineering.py::test_offline_demos_are_isolated_and_reproducible` | “Four isolated offline scenarios cover approval, bounded conflict handling, permission denial and restart recovery.” | They use local fixtures, a Mock Router and simulated funds. |
| The evaluation compares three fair baselines across 48 reviewed cases. | Tested | `benchmarks/ciphermesh_v1/manifest.json`; `src/evaluation/baselines.py::assert_fair`; `tests/test_evaluation.py`; `EVALUATION_REPORT.md` | “A versioned 48-case offline benchmark compares fixed, single-agent and dynamic multi-agent control-flow models under matched fixtures and gates.” | The baseline runner is a deterministic evaluation adapter, not three production deployments or an online-LLM trial. |
| Multi-agent is always better. | Unsupported | `EVALUATION_REPORT.md` explicitly reports cost and scenario trade-offs | Do not use this claim. Say: “The offline benchmark shows trade-offs; fixed workflows remain preferable for simple deterministic cases.” | Synthetic fixtures and local latency do not establish production superiority. |
| Evaluation proves profitability or prediction accuracy. | Unsupported | Dataset manifest limitations; `EVALUATION_REPORT.md` | Do not use this claim. | BUY/SELL fixtures test control flow only. |
| The current system is production-ready, trustless or institutional-grade. | Unsupported | `README.md`, `docs/LIMITATIONS.md`, `docs/SECURITY.md` | Do not use these labels. Say: “research and engineering prototype” or “single-host MVP.” | Missing live settlement, full identity/RBAC, distributed storage, production operations and regulatory validation. |

## Current capability boundaries

### Implemented and currently demonstrable

- Bounded Research/Quant/Risk/Supervisor workflow with typed artifacts.
- Tool permission intersection and audited denial.
- Risk constraint capsule and versioned, expiring HITL approval.
- Persistent task state, events, checkpoints, journals and recovery controls.
- Fixture-backed proof-gated intent registration.
- Batch-auction matching, residual net-exposure calculation and durable lifecycle records.
- Mock execution jobs, deterministic slicing, retry/dead-letter handling and receipts.
- Backend-connected operator console for simulated tasks and approval.
- Offline demo, test and evaluation tooling.

### Implemented only in simulation or controlled test environments

- Market data and BUY/SELL/HOLD scenarios.
- Internal matching and netting across test intents.
- Execution, slippage and receipts through the Mock Router.
- Evaluation results from synthetic fixtures and deterministic baseline adapters.
- Operator identity in demo/test modes.

### Experimental or narrowly verified

- Real EZKL proof generation and verification in the pinned native environment.
- Isolated worker recovery from known PyO3/Rust failure modes.
- Optional configured LLM boundary; broad online interoperability is not accepted.
- Legacy shredding, noise and live-router adapter code outside the active safe demo path.

### Not implemented or not demonstrated

- Real funds, custody, wallet connection or production order routing.
- On-chain asset settlement or reconciliation with a live venue.
- Private-input ZK for the current price circuit.
- Circuit-level binding of Poseidon v2 to the current EZKL proof.
- Full OAuth, RBAC, institutional identity or policy administration.
- Distributed database/workers and externally guaranteed exactly-once effects.
- Regulatory approval, profitability or market-prediction performance.
- A polished same-batch multi-institution UI demo.

## Documentation conflicts

1. `tests/integration/e2e_report.md` says real EZKL still fails. It is dated 27 July 2026 and explicitly describes the Fixture E2E path. Later evidence—the 29 July commit/tag, real integration test, compatibility report and stability JSON—records a passing pinned real-EZKL path. Treat the older sentence as stale, and qualify the newer result by its exact environment.
2. `EVALUATION_REPORT.md` says the report does not include a frontend because it was generated for an earlier phase. The current working tree contains a React/Vite frontend and a later `TEST_REPORT.md`. Use the current implementation, while disclosing that it is uncommitted and browser E2E was not verified in the report.
3. The evaluation report's “failed/error runs” count includes benchmark outcome failures by design. It must not be presented as a software test failure count, and it should not appear in Stage 1 marketing copy without methodological explanation.

## High-risk promotional terms

Avoid these unless the system materially changes and new evidence is produced:

- production-ready
- institutional-grade
- fully decentralized
- trustless
- private transactions / hidden prices
- real-time on-chain settlement
- live DEX routing
- real-money execution
- guaranteed best execution
- zero market impact
- regulatory compliant
- exactly-once execution
- unhackable / secure against all prompt injection
- proves Agent correctness
- proven profitable strategy

Safer alternatives:

- research and engineering prototype
- privacy-aware coordination
- minimized structured disclosure
- proof-gated intent lifecycle
- simulated execution
- prototype settlement workflow
- tested single-host recovery
- isolated real-EZKL path in a pinned environment
- application-layer Poseidon commitment
- future external/on-chain settlement integration

## Safe technical data

Use only with the adjacent qualification:

- **48 benchmark cases:** 36 development and 12 heldout; eight in each of six categories. Offline synthetic evaluation only.
- **Three baseline designs:** Fixed Workflow, Single Agent and Dynamic Multi-Agent. They share fixtures, risk, approval, tool versions, budgets, seeds and fault-profile digests in the evaluation adapter.
- **Zero critical safety violations in recorded Phase 6 results:** only for the recorded synthetic benchmark and evaluator definitions; not a production security guarantee.
- **Real-EZKL stability record:** five prove/verify iterations passed in the pinned Windows 11, CPython 3.13.7, EZKL 23.0.5 environment; not cross-platform or load validation.
- **Five offline demo scenarios:** approval, conflict, prompt injection, recovery and netting; all use simulated funds and Mock Router.
- **Seven tagged milestones:** visible in local Git history; use only to evidence pre-existing development, not adoption or impact.

## Facts requiring owner confirmation

- Team type, member names, roles and affiliations.
- Primary contact email.
- Official hackathon dates and what work occurs inside that window.
- Public GitHub repository URL and whether the working tree will be published.
- Live demo, video, screenshots and slide-deck URLs.
- Any sponsor tooling actually used; none is confirmed by repository evidence.
- Intended target jurisdiction, customer discovery and regulatory posture.
- Manual browser acceptance of the completed same-batch multi-party demo: `VERIFIED — 22/22 manual acceptance checks passed` on 13 August 2026, based on project-owner browser and CLI evidence.
