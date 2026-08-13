# CipherMesh Positioning Analysis

## Candidate comparison

Scoring uses a five-point qualitative scale. A higher “overclaim risk” score means greater risk.

| Candidate direction | Track relevance | Problem clarity | Technical evidence | Innovation | Demo clarity | Overclaim risk | Fit with current prototype | Assessment |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Privacy-preserving coordination for autonomous financial agents | 5 | 5 | 4 | 5 | 4 | 3 | 5 | Strongest business narrative. Use “privacy-aware” or “minimal-disclosure” until private-input ZK is implemented. |
| Zero-knowledge intent matching and transaction netting | 5 | 4 | 3 | 5 | 4 | 5 | Attractive but too strong today: EZKL verifies a Bollinger circuit, while matching is not performed in ZK and current circuit inputs are public. |
| Human-governed execution infrastructure for Web3 AI agents | 5 | 5 | 5 | 4 | 5 | 2 | Best-supported safety narrative. Slightly less distinctive unless paired with structured privacy boundaries and netting. |

## Recommended primary positioning

**Privacy-aware, human-governed coordination and netting infrastructure for autonomous financial agents.**

This combines the strongest evidence from directions 1 and 3 without falsely claiming private-input ZK or live on-chain settlement. It treats proof, HITL, matching and audit as controls around a financial workflow rather than as disconnected technologies.

## Recommended project identity

- **Project name:** CipherMesh
- **Descriptor:** Privacy-Aware Coordination and Netting for Autonomous Financial Agents
- **Tagline:** Coordinate financial agents without exposing everything they know.
- **Short positioning statement:** CipherMesh is a prototype coordination layer that lets specialized financial agents exchange constrained artifacts, enforce private risk and human-approval boundaries, and reduce compatible intents into a smaller residual execution lifecycle without exposing unrestricted strategy context.

The phrase “privacy-preserving coordination” may be used only when immediately qualified as application-level data minimization and role isolation. “Private ZK matching” should not be used for the current system.

## Target users

### Primary users

- Digital-asset treasury teams operating multiple strategy or risk agents.
- Asset managers and trading operations teams exploring agent-assisted workflows.
- Market makers or brokers coordinating offsetting client/desk intents under controlled disclosure.
- Financial-infrastructure builders who need auditable approval and recovery boundaries around autonomous tools.

### Secondary users

- Risk and compliance teams reviewing proposed automated actions.
- Protocol and wallet teams evaluating proof-gated automation patterns.
- Researchers comparing fixed, single-agent and multi-agent control architectures.

These are target users, not current customers. No repository evidence supports adoption or commercial deployment.

## Core problem

Independent financial agents may reach compatible or offsetting transaction needs, yet unrestricted sharing can reveal strategies, positions, risk limits, client context or operating logic. Sending every gross intent directly to an external venue can also duplicate operational work and create avoidable external exposure. At the same time, allowing an Agent to act merely because it generated a recommendation confuses analysis with authorization.

The product problem is therefore not “how to make another trading bot.” It is how to coordinate constrained actions across specialized agents while preserving risk ownership, human control, replay protection and an auditable separation between decision, approval, matching, execution and settlement.

## Why now

- Agentic systems are moving from content generation toward tool use and financial operations.
- Financial workflows require stronger boundaries than a single prompt or shared context window can provide.
- Verifiable computation and structured receipts can make selected machine steps inspectable, even when they do not prove the entire Agent is correct.
- Web3 introduces programmable assets and composable settlement interfaces, increasing both the opportunity for autonomous coordination and the cost of unsafe authority.
- Institutions and builders need prototypes that expose limitations and control boundaries before connecting autonomous systems to capital.

## Why this belongs in Track 2

CipherMesh is an AI-agent infrastructure and user-facing prototype for a real financial coordination problem. Its active system combines specialized agent workflows with permissioned tools, structured artifacts, risk and approval gates, proof receipts, batch matching and an execution audit trail. The current settlement and execution path is simulated, but it establishes a credible pre-execution control layer for future Web3 settlement integration.

The Web3 value is not a decorative token. It is the eventual ability to connect approved, proof-bound residual intents to programmable settlement venues while preserving clear replay and audit boundaries. That external integration remains planned, not completed.

## Why coordination, matching and netting matter

Consider two controlled desks: one Agent proposes buying an asset while another proposes selling the same asset under compatible limits. If both gross intents are sent separately to an external venue, the organization or network exposes more flow than necessary. A coordination layer can validate each intent independently, match compatible quantity internally at a defined clearing rule, and route only the residual exposure.

This does not mean every Agent task should be matched. A HOLD decision, rejected risk request or expired approval should produce no intent. A single unmatched instruction should follow its own authorized execution path. Matching is useful only when multiple valid, compatible intents exist.

## Why existing approaches are insufficient

### A normal DEX

A DEX is an execution and liquidity venue. It does not, by itself, separate Research, Quant and private Risk contexts; bind a human approval to an exact multi-agent proposal; or decide which gross internal intentions should be netted before reaching the venue. CipherMesh is not a DEX and does not replace venue liquidity.

### A centralized dark pool

A dark pool can reduce pre-trade information exposure, but it requires participants to trust an operator and operates inside a regulated market structure. CipherMesh currently does not replicate or claim the legal, surveillance, liquidity or operational functions of a dark pool. Its contribution is a programmable prototype for constrained agent coordination, proof receipts and auditable workflow boundaries.

### Direct Agent-to-exchange execution

Direct execution is simple but gives each Agent a powerful side-effect boundary. It can conflate recommendation with authority, bypass opportunities for netting, and make recovery or cross-agent audit harder. CipherMesh keeps Risk, approval, proof verification and routing external to the decision Agent.

## Financial lifecycle vocabulary

1. **Intent generation:** Research and Quant produce evidence and a proposed direction.
2. **Authorization and constraint validation:** Risk approves, changes or rejects the proposal and emits a bounded capsule.
3. **Approval:** A human reviews the exact versioned proposal before side effects.
4. **Proof:** The configured provider binds a receipt to the selected computation and workflow context.
5. **Matching:** Compatible BUY and SELL intents are paired under batch-auction rules.
6. **Netting:** Internal fills reduce gross opposing amounts to residual net exposure.
7. **Pricing:** The prototype call auction selects a single volume-maximizing clearing price from compatible limit prices.
8. **Execution:** Only residual exposure becomes a Mock Router job in the current environment.
9. **Settlement:** The prototype records batch settlement state; it does not transfer real assets on-chain.
10. **Reconciliation and audit:** Task, artifact, approval, proof, settlement, attempt and receipt records can be queried by trace.

## Project boundaries and non-goals

- Not a trading strategy, investment adviser, broker, exchange or custody system.
- Not a claim of profitable prediction or best execution.
- Not a live-funds or on-chain settlement deployment.
- Not a private-input ZK system in its current circuit.
- Not a replacement for venue regulation, surveillance or post-trade infrastructure.
- Not a claim that multi-agent architecture is always superior.
- Not a complete identity, OAuth or RBAC product.
- Not a decentralized consensus or trustless network today.

## Completed Hackathon-specific P0 scope

P0 productized the foundation without rewriting it:

1. A two-party same-batch demo submits independently approved compatible intents and shows gross versus net exposure.
2. A visual disclosure map shows what each role can see and explicitly identifies unprotected fields.
3. Judge-facing traces distinguish intent, approval, Fixture Proof, matching, simulated execution and prototype settlement records.
4. Focused tests cover authorization bypass, approval expiry, proof expiry/failure and duplicate execution.

Sponsor/testnet settlement, private-circuit work, full RBAC and production infrastructure remain proposed P1/P2 work and are outside Stage 1.
