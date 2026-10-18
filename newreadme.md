# CipherMesh

> A privacy-aware research platform for agentic transaction negotiation, verifiable evidence, deterministic coordination, and wallet-authorized settlement.

CipherMesh investigates how independently controlled financial agents can negotiate with private inputs, produce auditable evidence, authorize exact outcomes, and settle without giving an application unrestricted custody of their assets. The repository combines a broader agent research platform with a feature-branch extension named **Private Batch Settlement**.

This implementation is a research and testnet prototype. It is designed to make security, trust, privacy, and authorization boundaries visible; it is not a production exchange or custody system.

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Product Vision](#2-product-vision)
3. [Private Batch Settlement Contribution](#3-private-batch-settlement-contribution)
4. [End-to-End Workflow](#4-end-to-end-workflow)
5. [Demonstrated Settlement Scenario](#5-demonstrated-settlement-scenario)
6. [Architecture and Components](#6-architecture-and-components)
7. [Smart Contract Design](#7-smart-contract-design)
8. [Proof and Trust Model](#8-proof-and-trust-model)
9. [Privacy Model](#9-privacy-model)
10. [Repository Structure](#10-repository-structure)
11. [Local Demonstration](#11-local-demonstration)
12. [Testing and Verification](#12-testing-and-verification)
13. [Security Properties and Limitations](#13-security-properties-and-limitations)
14. [Current Status](#14-current-status)
15. [Academic Contribution Boundary](#15-academic-contribution-boundary)
16. [Documentation](#16-documentation)
17. [License and Research Notice](#17-license-and-research-notice)

## 1. Project Overview

CipherMesh is a research platform for private financial coordination between independently authorized agents and wallets. It addresses a problem that a conventional exchange form does not solve: a participant may need to use private policy, private research, verifiable computation, bounded negotiation, human approval, and durable recovery before any transfer is permitted.

The platform therefore separates evidence from authority. A proof can establish a computation, an application can check business rules, a matcher can calculate a deterministic allocation, and a wallet can authorize an exact result. None of those steps alone is treated as permission to move funds.

The complete conceptual pipeline is:

```text
Agent and private knowledge
  -> intent construction
  -> proof and commitment evidence
  -> deterministic matching and netting
  -> participant authorization
  -> atomic on-chain settlement
  -> receipt and event reconciliation
```

The current branch connects signed private intents, genuine off-chain EZKL verification, application-level checks, integer batch matching, participant-specific EIP-712 allocation signatures, exact ERC-20 allowances, one atomic settlement transaction, and indexed settlement history. The current implementation uses local or testnet assets and must be evaluated as a research prototype.

## 2. Product Vision

CipherMesh has a four-layer long-term research vision:

1. **Agent and private RAG.** Specialized agents use bounded tools, private context, structured artifacts, explicit risk policy, and human approval. The repository implements agent manifests, research and quantitative workflows, supervisor controls, HITL decisions, persistence, and recovery. Online LLM interoperability remains optional and is not the settlement trust anchor.
2. **ZK evidence and cryptographic commitments.** Computations can be verified separately from application assertions. The repository contains a real isolated EZKL path and commitment utilities, but the present Bollinger circuit does not bind an order or batch inside the circuit.
3. **Matching, netting, and coordination.** Deterministic rules turn compatible intents into inspectable allocations. The Private Batch Settlement path implements integer-only uniform-price matching for one pair and one batch. Older bilateral, netting, and strategic coordination capabilities remain research and compatibility tools.
4. **Privacy-aware execution and settlement.** Users authorize the exact allocation and retain assets in their wallets until atomic delivery-versus-payment. The V2 contract and Flask lifecycle implement this boundary for standard test ERC-20 tokens.

The wider vision includes stronger circuit-level binding, distributed persistence, production authentication, reviewed key management, and independently audited settlement. Those are research directions, not claims about the present code.

## 3. Private Batch Settlement Contribution

The `feat/sc6113-private-batch-settlement` branch adds an end-to-end multi-party settlement workflow to CipherMesh's main **Private negotiation** product path. It is not a separate course application or an isolated mini-DApp.

The contribution includes:

- three independently controlled MetaMask wallets;
- wallet-signed `IntentV2` orders;
- genuine EZKL proof verification in an isolated worker process;
- separate application checks for signatures, policy, direction, tokens, integers, nonce, and deadline;
- deterministic integer matching at one uniform clearing price;
- participant-specific allocation review;
- wallet-signed `UserAllocationApprovalV2` messages;
- exact ERC-20 allowances to the settlement contract;
- a short-lived, service-signed `BatchPermitV2` bound to the final batch and evidence roots;
- one atomic `settleBatch` transaction;
- `BatchSettled` and `FillSettled` audit events;
- durable Flask lifecycle state, receipt reconciliation, event indexing, and personal history.

This is more than a smart contract. The contract is the final enforcement layer, while the browser, wallet, worker, verifier service, matcher, persistence layer, and indexer establish the evidence and authorization chain that produces valid calldata.

## 4. End-to-End Workflow

1. Start a local EVM with chain ID `31337`.
2. Deploy tBTC, tUSDC, and `CipherMeshBatchSettlementV2` for three public participant addresses.
3. Load the generated local configuration and start the Flask lifecycle API.
4. Start the React/Vite frontend.
5. Generate three genuine EZKL proof files: Buyer A BUY, Buyer B BUY, and Seller SELL.
6. Connect Buyer A, Buyer B, and Seller through MetaMask.
7. Each wallet reviews and signs its server-generated `IntentV2` typed data.
8. Flask invokes the isolated EZKL worker, performs application checks, and runs deterministic matching.
9. Each participant reviews only their personal frozen allocation and signs `UserAllocationApprovalV2`.
10. Each participant approves the exact token debit to the V2 contract.
11. A participant requests the frozen calldata and submits `settleBatch` through MetaMask.
12. The UI distinguishes broadcast from a mined receipt and requires `receipt.status == 1`.
13. Flask indexes `BatchSettled` and both `FillSettled` events.
14. The application reconciles token balances, contract balances, events, and personal history.

```mermaid
flowchart LR
    UI[React Private Negotiation] <--> MM[Three MetaMask wallets]
    UI <--> API[Flask lifecycle API]
    API --> WK[Isolated EZKL worker]
    API --> MT[Deterministic integer matcher]
    API <--> DB[(SQLite lifecycle state)]
    MM -->|IntentV2 and AllocationV2 signatures| UI
    MM -->|approve and settleBatch| V2[CipherMeshBatchSettlementV2]
    API -->|BatchPermitV2| V2
    V2 <--> TOK[tBTC and tUSDC test tokens]
    V2 --> LOG[EVM receipt and event logs]
    LOG --> API
    API --> UI
```

The diagram shows trust and data flow, not complete confidentiality: settlement calldata and EVM logs become visible when the transaction is submitted.

## 5. Demonstrated Settlement Scenario

The tested batch uses tBTC with 8 decimals and tUSDC with 6 decimals. Both buyers are genuinely partially filled because each original order is larger than its allocation.

| Participant | Side | Original order | Filled | Unfilled | Exact payment | Exact receipt |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Buyer A | BUY | 6 tBTC | 4.8 tBTC | 1.2 tBTC | 309,600 tUSDC | 4.8 tBTC |
| Buyer B | BUY | 4 tBTC | 3.2 tBTC | 0.8 tBTC | 206,400 tUSDC | 3.2 tBTC |
| Seller | SELL | 8 tBTC | 8 tBTC | 0 tBTC | 8 tBTC | 516,000 tUSDC |
| **Batch total** |  |  | **8 tBTC** | **2 tBTC buy demand** | **516,000 tUSDC** | **8 tBTC** |

- Uniform clearing price: **64,500 tUSDC per tBTC**.
- Integer representation: **645 quote atoms per base atom**.
- Base transferred: `800,000,000` atoms.
- Quote transferred: `516,000,000,000` atoms.
- Base-token net change across participants: zero.
- Quote-token net change across participants: zero.
- Final V2 contract balances: zero tBTC and zero tUSDC.

The committed automated evidence executes this scenario on an isolated local Ganache EVM. The repository does not currently contain verified evidence for the proposed `0xf633...` hash, so this README does not present it as a completed manual transaction. No public Sepolia settlement is claimed.

## 6. Architecture and Components

| Component | Responsibility | Trust boundary | Repository path |
| --- | --- | --- | --- |
| `PrivateSettlementWorkspace` | Main wallet, intent, allocation, allowance, settlement, and history workflow | Browser state is not a confidentiality or authentication boundary | `frontend/src/private-settlement/PrivateSettlementWorkspace.tsx` |
| Flask private settlement API | Typed data, proof orchestration, intent checks, matching, permits, and lifecycle endpoints | Trusted service; must remain local or access-controlled | `src/private_settlement_api/app.py` |
| Lifecycle persistence | Transactional proposal state, signatures, receipt tracking, recovery, retention, and event cursor | SQLite is local single-instance state | `src/private_settlement_api/lifecycle.py` |
| Deterministic integer matcher | Uniform clearing, price priority, partial fills, exact integer quote amounts | Deterministic application logic; no fund authority | `src/private_settlement/matcher.py` |
| EIP-712 and commitment utilities | Cross-language digests and ordered evidence, check, intent, and fill roots | Encoding must agree with Solidity and fixed vectors | `src/private_settlement/eip712.py`, `src/private_settlement/commitments.py` |
| `EZKLProofProvider` | Real proof-provider integration | Verifies the configured artifact; does not prove intent semantics | `src/privacy/proof_provider.py` |
| Isolated EZKL worker | Executes prove/verify outside the long-lived web process | Controlled subprocess and pinned artifact boundary | `src/privacy/ezkl_worker.py`, `src/privacy/ezkl_worker_client.py` |
| `CipherMeshBatchSettlementV2` | Final signature, invariant, replay, deadline, and atomic DvP enforcement | Trusts the active verifier's permit for off-chain evidence checks | `contracts/src/CipherMeshBatchSettlementV2.sol` |
| ERC-20 test tokens | Disposable tBTC/tUSDC demonstration assets | Standard exact-transfer token behavior is assumed | `contracts/src/MockBTC.sol`, `contracts/src/MockUSDC.sol` |
| Deployment and audit scripts | Local/Sepolia preparation, public verification input, and receipt audit | Deployment credentials stay outside Git | `contracts/scripts/deploy-private-settlement-local.mjs`, `contracts/scripts/deploy-private-settlement-sepolia.mjs`, `contracts/scripts/audit-private-settlement.mjs` |
| Event indexer | Idempotent log scanning and canonical history | Chain receipt and canonical logs are authoritative | `src/private_settlement_api/lifecycle.py` |
| Automated suites | Digest compatibility, API/lifecycle, real proof, settlement, rollback, replay, and UI behavior | Test evidence is local unless explicitly identified otherwise | `tests/`, `tests/integration/`, `contracts/test/`, `frontend/src/private-settlement/` |

## 7. Smart Contract Design

`CipherMeshBatchSettlementV2` is a non-custodial batch settlement contract for one configured base/quote pair.

- **Domain separation:** EIP-712 name `CipherMeshPrivateSettlement`, version `2`, runtime chain ID, and the deployed contract address isolate signatures from V1, other chains, and other deployments.
- **Intent authorization:** every participant signs complete `IntentV2` terms, including identity, pair, tokens, side, quantity, limit, caps, nonce, deadline, and policy hash.
- **Allocation authorization:** every participant separately signs the exact batch hash, allocation digest, debits, credits, caps, nonce, and deadline.
- **Verifier authorization:** the active service signer signs `BatchPermitV2` over the batch hash, evidence/check roots, policy, verifier epoch, nonce, issue time, and deadline.
- **Verifier rotation:** changing or revoking the signer increments `verifierEpoch`, invalidating old permits.
- **Replay protection:** owner-scoped intent and allocation nonces, signer-scoped permit nonces, and batch status prevent successful reuse.
- **Deadlines:** the contract checks intent, batch, allocation, and permit validity against `block.timestamp`. Local manual configuration uses a two-hour intent and batch window; other environments retain shorter defaults unless explicitly configured.
- **Business invariants:** every fill uses the uniform clearing price, respects signed limits and remaining quantity, and has `quote = base * price` in minimum units.
- **User bounds:** aggregate payment cannot exceed `maxPayAtoms`, and aggregate receipt cannot fall below `minReceiveAtoms`.
- **Conservation:** aggregate base and quote debits must equal credits.
- **Exact transfers:** `SafeERC20` pulls only signed debit amounts even when allowance is larger.
- **Atomicity:** any failed check or token transfer reverts transfers, batch state, and nonce consumption together.
- **Reentrancy protection:** `nonReentrant`, state-before-external-call ordering, and adversarial token tests protect the settlement entry point.
- **Audit events:** `BatchSettled`, `FillSettled`, verifier rotation, and nonce cancellation events support reconstruction and history.

Fee-on-transfer, rebasing, and other nonstandard accounting tokens are unsupported. The exact balance-delta checks are designed for standard ERC-20 behavior.

The contract does **not** verify an EZKL proof directly.

## 8. Proof and Trust Model

The verification boundary has four distinct layers:

| Layer | What it establishes | What it does not establish |
| --- | --- | --- |
| **1. EZKL proof** | The configured Bollinger signal computation over public inputs and outputs | Intent ID, wallet, direction, quantity, limit, tokens, nonce, fills, or batch identity |
| **2. Application intent check** | Wallet signature recovery, signal-to-side policy, allowed pair/tokens, integer bounds, nonce, and deadline | A circuit-level proof of those intent fields |
| **3. `BatchPermitV2`** | The trusted verifier attests the final batch hash, proof evidence root, intent check root, policy, epoch, and expiry | Direct on-chain EZKL verification |
| **4. Settlement contract** | Signed intent/allocation identity, roots, limits, conservation, replay, deadline, allowance, and atomic transfer rules | Correctness of the off-chain verifier beyond its signed permit |

The following limitations are fundamental to the present prototype:

- EZKL verification occurs **off-chain**.
- The settlement contract does **not** directly verify an EZKL proof.
- The circuit proves the Bollinger signal computation over public inputs.
- It does not cryptographically bind the proof to an order ID, wallet, amount, limit, nonce, or batch.
- Flask performs the application-level association and signs `BatchPermitV2`.
- The verifier service is therefore a trusted boundary. A compromised signer can falsely attest evidence or intent checks.
- The current artifact declares `check_mode=UNSAFE` and must be explicitly enabled for the local research flow.
- This implementation is not production privacy infrastructure.

User allocation signatures, allowance, contract invariants, and atomicity still limit asset movement if the verifier is dishonest, but they cannot make a false proof assertion true.

## 9. Privacy Model

| Surface | Information available |
| --- | --- |
| Browser | Current drafts, selected proof bytes, connected account, personal allocation, configuration, and transaction state |
| MetaMask | Connected address, EIP-712 messages, chain, token approvals, and settlement transaction details |
| Flask backend | Submitted intents and proof data during processing, all application checks, frozen batch, permits, signatures, and lifecycle state |
| EZKL worker | Pinned artifact identity, proof body, public instances, outputs, and decoded signal |
| SQLite | Audit IDs, signed lifecycle records, frozen batch data, signatures, receipt metadata, and index cursor; raw proof bodies are not retained by the lifecycle store |
| Deterministic matcher | Validated integer intent terms required to compute price and fills |
| Settlement calldata | Participant addresses, intents, evidence/check metadata, fills, signatures, deadlines, and permit; publicly inspectable after submission |
| Blockchain events | Batch and fill identifiers, participants, exact filled amounts, price, transaction, block, and log coordinates |
| Token balances and allowances | Public wallet balances, approval amounts, transfer history, and final changes |

The UI displays allocations per connected participant, but the local Flask API currently has no production user authentication. Anyone who can reach it may be able to request service data. Keep it on loopback or behind appropriate controls.

This prototype does not provide complete on-chain transaction confidentiality. It explores controlled disclosure, verifiable computation, explicit trust boundaries, and wallet authorization before public settlement.

## 10. Repository Structure

```text
CipherMesh/
├── contracts/
│   ├── src/                         # V1, V2, digest harness, and test tokens
│   ├── test/                        # Solidity/Ethers V1, V2, vector, and adversarial tests
│   └── scripts/                     # Compile, local/Sepolia deploy, verify, and audit tools
├── src/
│   ├── private_settlement/          # Protocol models, commitments, EIP-712, matcher
│   ├── private_settlement_api/      # Flask API, lifecycle, persistence, indexer
│   └── privacy/                     # Proof providers and isolated EZKL worker
├── frontend/src/private-settlement/ # Primary Private negotiation workspace
├── protocol/private-settlement/     # Canonical cross-language V2 test vector
├── docs/private-settlement/         # Current product protocol and runbooks
├── docs/sc6113/                     # Historical course-phase records
├── tests/                           # Python unit and regression suites
├── tests/integration/               # Real EZKL and local-EVM integration
├── experiments/ezkl/                # EZKL probes and stability experiments
└── scripts/                         # Proof generation and product utilities
```

Generated artifacts, proof bodies, local keys, runtime configuration, and SQLite databases are intentionally excluded from this tree.

## 11. Local Demonstration

### 11.1 Prerequisites and dependencies

Use Python 3.11 or newer, Node.js 22 or newer, npm, MetaMask, and three disposable local-demo accounts.

```powershell
cd D:\CipherMesh
python -m pip install -r requirements.txt -c constraints-app.txt
python -m pip install -r requirements-ezkl.txt

cd D:\CipherMesh\contracts
npm ci

cd D:\CipherMesh\frontend
npm ci
```

Compile the Solidity contracts:

```powershell
cd D:\CipherMesh\contracts
npm run compile
```

### 11.2 Start Ganache

Run Ganache in its own terminal:

```powershell
cd D:\CipherMesh\contracts
npx ganache --server.host 127.0.0.1 --server.port 8545 --chain.chainId 31337 --wallet.totalAccounts 10 --logging.quiet
```

Use only these public local demonstration addresses:

| Role | Public address |
| --- | --- |
| Buyer A | `0xE559AAb4d4612b26ceCDCF5218aFe5dF9AB645E6` |
| Buyer B | `0xA888a814420e2458e90D3CcFDaF48a84704d4316` |
| Seller | `0x1e4FBf9B334678c5d646338D2807bEf156eA2d85` |

Never place the corresponding private keys or mnemonic in this repository or terminal history.

### 11.3 Deploy and start Flask

In a second terminal:

```powershell
cd D:\CipherMesh
node contracts/scripts/deploy-private-settlement-local.mjs 0xE559AAb4d4612b26ceCDCF5218aFe5dF9AB645E6 0xA888a814420e2458e90D3CcFDaF48a84704d4316 0x1e4FBf9B334678c5d646338D2807bEf156eA2d85
. .runtime/private-settlement/local-api.ps1
python -m src.private_settlement_api
```

Dot-sourcing loads the ignored runtime configuration into the current process. Do not print or copy its contents.

The local deploy script explicitly enables a two-hour (`7200` second) IntentV2 and frozen BatchV2 window. AllocationV2 and `BatchPermitV2` extend by the configured five-minute grace. Sepolia and other configurations do not automatically inherit this local acceptance window.

### 11.4 Start the frontend

In a third terminal:

```powershell
cd D:\CipherMesh\frontend
npm run dev
```

Open `http://127.0.0.1:5173/private-negotiation`.

### 11.5 Generate genuine proof files

Generate three independent proof submissions:

```powershell
cd D:\CipherMesh
python scripts/generate-private-settlement-proof.py --side BUY --output .runtime/private-settlement/buyer-a-buy-proof.json
python scripts/generate-private-settlement-proof.py --side BUY --output .runtime/private-settlement/buyer-b-buy-proof.json
python scripts/generate-private-settlement-proof.py --side SELL --output .runtime/private-settlement/seller-sell-proof.json
```

The output files are runtime data and must not be committed.

### 11.6 Three-wallet MetaMask flow

1. Add the local RPC `http://127.0.0.1:8545` with chain ID `31337` to MetaMask.
2. Connect Buyer A, load the 6 tBTC BUY example, select Buyer A's proof, and sign `IntentV2`.
3. Switch to Buyer B, load the 4 tBTC BUY example, select Buyer B's proof, and sign `IntentV2`.
4. Switch to Seller, load the 8 tBTC SELL example, select the SELL proof, and sign `IntentV2`.
5. Submit the three staged intents and wait for genuine worker verification and matching.
6. Switch through the three participants, inspect each frozen allocation, and sign `UserAllocationApprovalV2`.
7. Approve exactly `309600000000` quote atoms for Buyer A, `206400000000` quote atoms for Buyer B, and `800000000` base atoms for Seller.
8. With a participant connected, review and submit the frozen `settleBatch` call.
9. Wait for receipt status `1`, then sync events and confirm indexed `BatchSettled` and `FillSettled` history.
10. Compare balances and confirm that the contract retains neither token.

Restarting Ganache creates a new chain state even when the chain ID is unchanged. Redeploy the contracts, reload the newly generated Flask configuration, restart Flask, refresh the frontend, generate or select valid proofs, sign new intents and allocations, and approve the newly deployed V2 contract. MetaMask may also require its local account activity/nonce cache to be reset.

## 12. Testing and Verification

The latest committed verification for the local acceptance stabilization records:

| Scope | Command or suite | Latest result |
| --- | --- | --- |
| Frontend lint | `npm run lint` | Passed |
| TypeScript and production build | `npm run build` | Passed |
| Frontend tests | `npm test` | 78 passed |
| Python API, lifecycle, matcher, and digest tests | targeted `pytest` suites | 20 passed |
| Genuine EZKL integration | `tests/integration/test_private_settlement_service_real.py` | 15 passed |
| Solidity V1/V2, digest, and adversarial regression | `cd contracts; npm test` | 13 passed |
| Deployment tooling | `cd contracts; npm run test:deployment` | 5 passed |
| Python bytecode compilation | `python -m compileall` | Passed |
| Isolated Ganache two-hour smoke | V2 contract test suite | Passed; 507,286 gas for that local case |

The automated coverage includes:

- fixed Python/TypeScript/Solidity EIP-712 vectors;
- three genuine proof verifications and evidence-to-intent application binding;
- deterministic partial-fill matching and conservation;
- three allocation signatures and exact allowances;
- one successful atomic settlement with one `BatchSettled` and two `FillSettled` events;
- final balance reconciliation and zero contract token balances;
- invalid signatures, domain, chain, contract, token, batch, fill, evidence/check root, limit, cap, and minimum-receive rejection;
- expired intent, batch, permit, cancelled nonce, and replay rejection;
- insufficient balance and allowance rollback;
- late `transferFrom` failure rollback;
- over-allowance exact-spend behavior;
- malicious reentrancy attempts and verifier rotation;
- frontend account isolation, receipt validation, allowance re-read, and explicit disabled reasons.

Frontend wallet tests use an injected-provider test double. The integration suite uses local wallets and Ganache. Neither is evidence of a completed human MetaMask walkthrough or a public Sepolia deployment.

Deployment tooling has five dedicated tests under `contracts/test/deployment-script.testcase.mjs`; they prepare and validate deployment boundaries but do not prove that a public deployment occurred.

## 13. Security Properties and Limitations

- **Trusted verifier risk:** the active verifier can attest incorrect off-chain proof or application checks. Verifier epoch rotation limits old permits but does not remove the trust assumption.
- **Key separation:** verifier and optional operator keys have different roles and must not be reused. Participant private keys remain in MetaMask.
- **Local API exposure:** Flask proof upload, permit issuance, allocation lookup, and relay surfaces lack production authentication and must not be exposed publicly.
- **SQLite scope:** the current lifecycle store is suitable for one local service instance, not distributed workers or high availability.
- **UNSAFE artifact:** `check_mode=UNSAFE` requires an explicit research opt-in and is not a production proof-security claim.
- **No direct proof verification:** Solidity verifies a service permit, not EZKL proof bytes.
- **Token assumptions:** only standard exact-transfer ERC-20 behavior is supported; fee-on-transfer and rebasing tokens are excluded.
- **Audit status:** no independent contract security audit or formal verification has been completed.
- **Evidence scope:** local Ganache transactions are reproducible local evidence, not public testnet evidence.
- **Browser state:** intent drafts and proof selections are memory-local; account, chain, or contract changes clear account-scoped transaction state. The server remains the durable lifecycle authority.
- **Deadlines and replay:** signatures are scoped by chain, contract, protocol version, nonce, batch, and deadline. Expired signed objects cannot be silently extended; existing ERC-20 approvals remain until changed by the wallet.
- **On-chain visibility:** transaction calldata, events, balances, addresses, and approvals are public after submission.

## 14. Current Status

### Completed and supported by the repository

- V2 protocol specification and canonical digest vectors;
- deterministic integer matcher with partial fills;
- V2 atomic DvP smart contract and standard test tokens;
- Flask proposal lifecycle, persistence, recovery, and event indexing;
- genuine isolated EZKL worker integration;
- separate application intent checks and trusted permit issuance;
- user allocation signature collection;
- integrated Private negotiation React/MetaMask workflow;
- exact allowance and participant-submitted settlement paths;
- receipt, event, balance, and personal-history reconciliation;
- local/Sepolia deployment, verification, and audit tooling;
- automated local three-wallet Ganache settlement evidence;
- V1/V2 and adversarial regression coverage.

### Not completed or not evidenced in the repository

- documented human MetaMask acceptance of the current productized build;
- public Sepolia deployment and settlement evidence;
- public contract source verification for an actual deployment;
- production authentication and authorization;
- distributed production persistence;
- independent smart-contract security audit;
- production-safe EZKL artifact;
- direct on-chain EZKL verification;
- production key management and rotation operations.

## 15. Academic Contribution Boundary

CipherMesh existed before this course branch as a wider research platform containing agent orchestration, private negotiation experiments, proof-provider infrastructure, strategic coordination, netting, testnet adapters, persistence, HITL controls, and evaluation tooling.

The isolated course branch contributes the **Private Batch Settlement** workflow: protocol specification, deterministic matching rules, EIP-712 identities and fixed vectors, the real-proof/service trust boundary, the V2 settlement contract, Flask lifecycle and indexing, the integrated MetaMask frontend, deployment and audit tooling, and the associated test evidence.

V1 behavior and the original mainline were not replaced. Development remained isolated on:

```text
feat/sc6113-private-batch-settlement
```

The course identifier belongs to academic history and submission context. It is not the CipherMesh product name, runtime API identity, or visible application module.

## 16. Documentation

- [Private Batch Settlement protocol](docs/private-settlement/PROTOCOL.md)
- [Flask backend and lifecycle](docs/private-settlement/BACKEND.md)
- [Local runbook](docs/private-settlement/LOCAL_RUNBOOK.md)
- [Sepolia deployment runbook](docs/private-settlement/SEPOLIA_RUNBOOK.md)
- [Integrated product flow](docs/private-settlement/PRODUCT_FLOW.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Architecture boundaries](docs/ARCHITECTURE_BOUNDARIES.md)
- [Runtime and HITL](docs/RUNTIME_AND_HITL.md)
- [Security](docs/SECURITY.md)
- [Known limitations](docs/LIMITATIONS.md)
- [ZK threat model](ZK_THREAT_MODEL.md)
- [Evaluation report](EVALUATION_REPORT.md)

Historical phase documents remain under `docs/sc6113/` for academic traceability. Their older names and paths describe the repository at those historical commits; current commands and product names come from `docs/private-settlement/`.

## 17. License and Research Notice

CipherMesh is licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for the repository copyright notice.

This repository is a research and educational prototype. It is not financial advice, a broker, an exchange, audited custody software, or production deployment guidance. Use only disposable local or testnet assets. Do not use it to custody or transfer real funds.
