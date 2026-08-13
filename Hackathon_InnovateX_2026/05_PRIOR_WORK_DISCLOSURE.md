# CipherMesh Prior Work Disclosure

## Full English version

CipherMesh builds on a pre-existing research and engineering foundation. Repository history records tagged milestones in July 2026 for the non-EZKL test baseline, proof-provider abstraction, persistent execution lifecycle, heterogeneous agent protocol, dynamic agent runtime and human approval, offline architecture evaluation, and isolated real-EZKL worker path. The current working tree also contains engineering documentation, configuration profiles, a backend-connected operator console, database migration material and reproducible demo tooling.

These components were not created from scratch for NTU InnovateX Hackathon 2026 and will not be presented as hackathon-only work.

For InnovateX 2026, the contribution productizes a specific real-world use case: privacy-aware coordination and netting among independently governed financial agents. Completed P0 work packages a two-party same-batch demonstration, makes disclosure and authorization boundaries understandable to non-specialist judges, produces hackathon-specific supporting material, and validates success and failure stories. A narrowly scoped testnet settlement interface remains future work and may be evaluated only if it is implemented, safely reviewed and clearly separated from the current simulated path.

At the time of this disclosure, the repository demonstrates simulated execution with a Mock Router and no real funds. Its optional real-EZKL path has been tested in one pinned native environment, but current circuit inputs and outputs are public and the Poseidon v2 application commitment is not constrained inside that circuit. Live on-chain settlement, production identity/RBAC and private-input ZK remain future work. The P0 multi-principal same-batch UI flow is implemented and tested in simulation.

On 11 August 2026, hackathon-specific P0 work added resource-bound two-party
approval bindings, coordinated same-batch settlement, exact Decimal netting,
residual-only Mock Router execution, a Batch & Netting UI, a Privacy &
Disclosure UI/Markdown matrix, and a deterministic CLI scenario. These changes
are included in the reviewed `innovatex-stage1-freeze` publication scope.

Hackathon-specific source and tests: `src/coordination.py`,
`src/layer2_cow/netting.py`, `src/privacy/disclosure.py`, migration
`0002_innovatex_p0`, `tests/test_innovatex_p0.py`, and the corresponding
frontend components/tests. P0 completion date: 11 August 2026; final offline
reverification date: 13 August 2026.

The pre-existing BatchAuction, approval runtime, proof-provider boundary and
Mock execution lifecycle remain prior work. The dual-principal composition,
resource binding, shared-batch read model, exact netting presentation and
disclosure UX are the InnovateX-specific contribution.

## Pre-existing versus planned

| Capability or deliverable | Pre-existing foundation | Hackathon status at drafting | Required wording |
| --- | --- | --- | --- |
| Agent manifests and Tool Registry | Yes; tagged protocol foundation | No new hackathon implementation confirmed | “Built on a pre-existing agent protocol.” |
| Research, Quant, Risk and Supervisor roles | Yes | No new role confirmed | “Existing specialized roles.” |
| Dynamic runtime, budgets and state machine | Yes; tagged runtime milestone | No new runtime change confirmed | “Existing bounded runtime.” |
| Risk ConstraintCapsule and exact-plan HITL | Yes | Product explanation may be improved | “Existing risk and approval foundation; hackathon packaging planned.” |
| Fixture/Mock/EZKL proof-provider boundary | Yes | No new proof system confirmed | “Existing provider boundary.” |
| Isolated real-EZKL path | Yes; pinned environment evidence | No broader validation confirmed | “Previously tested in a pinned native environment.” |
| Batch auction, matching and residual net exposure | Yes | Dual-principal shared-batch composition Implemented/Tested | “Pre-existing engine; InnovateX work added the reproducible two-party closed loop.” |
| Mock execution worker and audit lifecycle | Yes | Demo presentation may be improved | “Existing simulated lifecycle.” |
| Evaluation dataset and three baseline adapters | Yes | A narrower demo evaluation may be added | “Pre-existing synthetic architecture benchmark.” |
| React operator console | Present in current working tree | Batch/netting and disclosure views Implemented/Tested | “Pre-existing console extended with InnovateX-specific demo views.” |
| Two-party same-batch product demo | Engine foundation predates hackathon | Implemented/Tested in simulation | “The InnovateX P0 demo uses Fixture Proof, Mock Router and simulated funds.” |
| Disclosure/visibility map | Not identified in the tagged foundation | Implemented/Tested in P0 | “InnovateX P0 added the Privacy & Disclosure UI and machine-readable matrix.” |
| Sponsor or testnet integration | Not identified | Proposed only if selected | Do not name a sponsor until implemented. |
| Live funds / on-chain settlement | No | Out of current scope | “Future integration; not currently implemented.” |

## Devpost short version

CipherMesh builds on a pre-existing engineering foundation that already includes specialized agent roles, a bounded runtime, Risk/HITL gates, proof-provider abstraction, batch matching, a simulated execution lifecycle and offline evaluation. For InnovateX 2026, we implemented and tested a focused multi-party coordination and netting P0 use case, judge-facing Batch/Netting and Privacy/Disclosure views, and hackathon-specific validation and presentation material. The `innovatex-stage1-freeze` tag identifies the reviewed publication scope. We do not present simulated execution, public-input EZKL or planned settlement integration as production or live on-chain capability.

## Pitch-deck one-line version

**Built on prior agent-runtime and simulated-lifecycle research; InnovateX work focuses on a new multi-party product story, demo packaging and clearly tracked validation.**

## Oral answer if a judge asks

“The core engineering foundation predates the hackathon, and our Git history makes that visible. It already had the specialized agents, control runtime, approval, proof-provider boundary, batch engine and simulated execution lifecycle. Our InnovateX contribution is not pretending to rebuild all of that. We are focusing the technology on a clear financial-agent coordination use case, packaging a multi-party netting demo, improving the disclosure and safety story, and tracking every hackathon-specific deliverable separately. Anything not completed by judging will stay labelled as planned.”

## How to avoid misleading attribution

1. Add the official hackathon start and end timestamps supplied by the event owner; do not infer them from repository dates.
2. Record the pre-hackathon commit/tag and create a separate branch or change log for hackathon work.
3. In every deck and video, use “existing foundation” and “hackathon contribution” as separate labels.
4. Use past tense only for repository-evidenced work.
5. Same-batch UI packaging is Implemented/Tested in simulation; continue using future tense for sponsor integration, testnet settlement and private-input ZK until completed.
6. Do not use the total age or test count of the foundation as evidence of hackathon output.
7. Keep simulated, Fixture and real-EZKL modes visually distinct.
8. If a planned item is not finished, remove it from “Current Progress” rather than weakening its definition.

## Final completion record

Fill this in before submission:

| Field | Value |
| --- | --- |
| Official hackathon development window | `[USER REQUIRED: START — END — TIMEZONE]` |
| Pre-hackathon reference commit/tag | `8ba44c29c58b3be012e9f69b365aac01877308d0 / real-zk-worker-v1` |
| Hackathon branch or commit range | `main`; reviewed publication tagged `innovatex-stage1-freeze` |
| Completed hackathon deliverables | Resource-bound dual approvals; shared-batch 100/80 netting; residual-only simulated job; Netting and Privacy views; P0 tests and submission material. |
| Planned but incomplete deliverables | Sponsor/testnet settlement, private circuit/Poseidon binding, full RBAC, production infrastructure and deployment. |
| Team member responsible for disclosure review | `[USER REQUIRED: NAME]` |
