# CipherMesh Judging Alignment

## Technical Quality — 30%

### Current evidence

- Explicit task state machine and bounded Supervisor action set.
- Separate Agent manifests, schema-validated tools and structured artifacts.
- Risk capsule plus versioned, expiring, digest-bound human approval.
- Provider-neutral proof boundary with Fixture/Mock and isolated real-EZKL implementations.
- Verified-intent replay checks, transactional settlement/job creation and durable worker lifecycle.
- Checkpoints, node journals, leases, retry/dead-letter behavior and idempotency tests.
- Backend-connected operator console and structured API errors.
- Synthetic negative controls for safety, privacy and evaluator behavior.
- InnovateX P0 dual-principal scenario: independent resource-bound approvals,
  one shared batch, exact gross/match/net accounting and one residual-only Mock
  Router job.
- Machine-readable Privacy & Disclosure matrix that explicitly labels current
  non-protected and audit-only fields.

### Current P0 verification (reverified 13 August 2026)

- Backend: 379 collected; 378 non-EZKL passed; 13 P0-specific tests passed; one real-EZKL test deselected.
- Frontend: lint/typecheck/build passed; 36 Vitest tests passed.
- Deterministic CLI: BUY 100 + SELL 80 → match 80 → residual BUY 20 → one
  completed simulated job.
- Safety negative paths: wrong approver, rejection, expiry, binding tamper,
  duplicate/concurrent settlement and direct-resume bypass are covered.

### Emphasize

- Architectural boundaries and failure behavior, not the number of frameworks.
- The distinction between recommendation, authorization, proof, matching and effect.
- Honest Proof semantics and isolation of the EZKL worker.
- Evidence from named tests, traces and machine-readable reports.

### Current gaps

- SQLite single-host architecture.
- Project-owner manual browser acceptance passed 22/22 checks on 13 August 2026; container runtime remains unverified.
- No production identity/RBAC or distributed worker validation.
- Current EZKL circuit has public inputs and no circuit-level Poseidon binding.
- Same-batch multi-party flow is not packaged as one judge-facing demo.

### Do not overclaim

- Production readiness, exactly-once delivery, private ZK matching, live settlement or complete prompt-injection security.

### Recommended line

**“CipherMesh makes each financial side-effect cross explicit, independently testable boundaries for permission, Risk, human approval, proof verification and replay control.”**

## Real-World Impact — 25%

### Current evidence

- The batch engine can internally fill compatible opposing intents and calculate residual net exposure.
- Risk revision can reduce an approved quantity before intent creation.
- HOLD, rejection and expiry stop before downstream side effects.
- Persistent traces connect approval, settlement record, execution job and receipt.

### Emphasize

- Target users: treasury, trading operations, market makers, brokers and risk teams exploring agent-assisted workflows.
- Business value hypothesis: coordinate without pooling unrestricted context, avoid treating recommendations as authority, and reduce unnecessary gross external flow when compatible intents exist.
- Operational value: clearer recovery, reconciliation and incident review.

### Current gaps

- No customer interviews, pilots, live venue integration or measured savings.
- No regulatory or legal validation.
- No evidence of real fee, slippage or market-impact reduction.
- No production reconciliation with custodians, brokers or chains.

### Do not overclaim

- Adoption, profitability, best execution, guaranteed market-impact reduction or compliance.

### Recommended line

**“The prototype tests a practical hypothesis: independently governed agents can coordinate and net authorized intents before exposing residual flow to an external venue.”**

## Innovation — 20%

### Current evidence

- Privacy-aware role separation plus minimal structured artifacts.
- Risk and human authority remain external to Agent recommendation.
- Proof-bound intent registration precedes batch matching.
- Dynamic replanning is compared honestly with fixed and single-agent alternatives.
- Recovery and audit are treated as product controls rather than afterthoughts.

### Emphasize

- The combination of minimal disclosure, exact-plan approval, proof receipts and pre-execution netting.
- The system's refusal to equate “more agents” with “better.”
- ZK as a narrowly stated verification tool rather than a blanket privacy label.

### Current gaps

- Matching itself is not performed in ZK.
- Current data-minimization policy is application-enforced, not a multiparty cryptographic protocol.
- A live Web3 settlement interface is absent.

### Do not overclaim

- Novel cryptographic protocol, trustless dark pool, private order book or zero-knowledge matching.

### Recommended line

**“CipherMesh is innovative not because it stacks Agent and ZK terminology, but because it keeps intelligence, risk ownership, authorization and execution as separate, auditable powers.”**

## Demo and Presentation — 15%

### Current evidence

- React operator console with task creation, timeline, artifacts, approval, evaluation and ZK-boundary views.
- Reproducible CLI scenarios for approval, conflict, prompt injection and recovery.
- Clear simulation banners and explicit Fixture/EZKL provider modes.
- Architecture, limitation and demo documentation already exists.

### Emphasize

- One user story: two independently approved opposing intents become a smaller residual exposure.
- One normal path and one safety path.
- A visible sequence number and outcome at every stage.
- A permanent “Simulated funds / Mock Router” disclosure.

### Current gaps

- The two-party same-batch P0 flow and operator views are implemented and tested in simulation.
- Current screenshots/video/supporting links are not supplied.
- Browser E2E was marked not verified in the latest report.
- Team presentation and contact details are missing.

### Do not overclaim

- Do not simulate a live chain in a screenshot without labelling it as a concept.

### Recommended line

**“In two minutes, judges will see a proposal cross Risk and human approval, become a verified intent, reduce into net exposure and produce a simulated receipt—or fail safely before any side effect.”**

## Track Relevance — 10%

### Current evidence

- Specialized agentic workflow with tool selection and bounded replanning.
- User-facing financial-operations console.
- Proof-receipt and programmable-intent architecture relevant to Web3 automation.
- Batch matching and residual execution abstraction suitable for future programmable settlement.

### Emphasize

- Real-world financial-agent coordination, not a generic chatbot.
- Web3 as programmable external settlement and verification infrastructure, not a token add-on.
- Human governance and safety as prerequisites for autonomous on-chain tools.

### Current gaps

- No current on-chain transaction, smart contract, wallet or testnet settlement.
- Online-LLM acceptance is limited; core demos use deterministic offline providers.

### Do not overclaim

- Decentralization, live smart-contract integration or autonomous on-chain execution.

### Recommended line

**“CipherMesh is a Track 2 agentic application because it turns specialized Agent outputs into constrained, proof-bound intents designed for accountable Web3 settlement integration.”**

## Submission priority matrix

| Priority | Action | Scoring benefit | Evidence needed |
| ---: | --- | --- | --- |
| 1 | Package the two-party same-batch gross-to-net demo — completed P0 | Impact, Demo, Innovation | Reproducible CLI, API/service tests and UI |
| 2 | Add a disclosure/permission diagram — completed P0 | Technical, Innovation, Presentation | Machine-readable role-to-field matrix and Markdown |
| 3 | Record one expiry or permission-denial path — covered by automated negative controls | Technical, Demo | Tests verify no downstream side effects |
| 4 | Publish a concise architecture and limitation slide | Technical, Integrity | Links to current docs and threat model |
| 5 | Identify sponsor/testnet work only if actually implemented | Track | Commit, configuration and testnet transaction evidence |
| 6 | Add customer/problem validation | Impact | Interview notes or letters with permission |

## Overall judging strategy

Lead with the coordination problem, then explain why authority and information boundaries matter, then show the gross-to-net user story. Introduce Agent roles, ZK, HITL and batch auctions only as mechanisms that solve those problems. End with the simulation boundary and a specific hackathon development plan. Credibility is a competitive advantage for this project; a narrower verified claim is stronger than an expansive Web3 claim that judges can disprove in one question.
