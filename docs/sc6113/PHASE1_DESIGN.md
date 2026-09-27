# SC6113 Private Batch Settlement DApp — Phase 1 Design

Status: design only. This document describes a course-project branch and does
not change the existing CipherMesh negotiation, Layer 2 settlement, or testnet
demo paths. Target chain: Sepolia (`chainId=11155111`), test assets only.

**Feasibility update:** `PHASE2A_EZKL_FEASIBILITY.md` records a real-proof audit.
It supersedes any implication below that the current proof provider already
cryptographically binds receipt fields to an intent. The current EZKL circuit
proves its public Bollinger input/output relation; intent matching is a
separate service/application check.

**Phase 2B protocol amendment:** `PHASE2B_PROTOCOL.md` freezes the isolated V2
typed fields, domain, integer price unit, fill-root encoding and digest vectors.
Where this earlier proposal differs—especially the token-price scale and
canonical hash details—the Phase 2B amendment is authoritative. V1 and main
CipherMesh paths remain unchanged.

## 1. Audit basis and reuse map

Audit was performed on `feat/sc6113-private-batch-settlement` at baseline
`547d0f541982647baa60eb3a564d2daa06793d42`; the worktree was clean. The source
references below are the evidence for reuse judgments. “Verified” means the
repository code or its tests establish the behavior; it does not mean a public
Sepolia deployment has been independently confirmed.

| Existing capability and evidence | Fit for this branch | Verified fact | Assumption / work still needed |
|---|---|---|---|
| Atomic two-party test-token DvP: `contracts/src/CipherMeshTestnetSettlementV1.sol`; `contracts/test/settlement.test.mjs`; `src/testnet/models.py` | Adapt, do not extend in place | `SettlementPlanV1` binds two principals, token addresses, amounts, residual, deadline, two nonces and mechanism version using EIP-712. EVM domain binds chain ID and verifying contract. Both signatures are checked; nonce/plan replay is rejected; SafeERC20 transfers roll back atomically. Tests cover mutation, wrong signer/domain, replay, expiry and insufficient allowance rollback. | It cannot settle three or more users, a fill list, proof permit, or a batch digest. Add a separate V2 batch contract/plan and keep V1 intact. |
| Sepolia deployment, signed-plan persistence and receipt reconciliation: `src/testnet/service.py`, `src/testnet/worker.py`, `src/testnet/adapter.py`, `src/testnet/cli.py`, `src/layer2_cow/db.py`; `tests/test_testnet_settlement.py`; `docs/testnet/SEPOLIA_DEMO.md` | Adapt selectively | Existing worker has durable jobs, leases, attempt records, transaction lookup, confirmation depth, event/digest checks and balance delta reconciliation. Existing CLI can prepare, sign, submit and verify. Contract tests use Ganache; documentation distinguishes local tests from a public deployment. | Existing signing flow is role-key/CLI based, not browser MetaMask. The worker and reconciliation logic are for one buyer/seller plan and need batch-aware plan/event parsing. No usable public deployment or funded student accounts are evidenced by this audit. |
| Existing Python batch auction: `src/layer2_cow/engine.py`, `src/layer2_cow/models.py`; tests `tests/test_full_loop.py`, `tests/test_execution_lifecycle.py` | Reference only; implement an exact branch-local matcher | `BatchAuctionEngine` calculates maximum volume, midpoint of best price interval and pro-rata allocations; these tests exercise clearing/fill behavior. | It materializes Float64, uses epsilon comparisons/rounding, and is not safe as the source of token base units or an on-chain commitment. It lacks the new Intent/Batch state and signed allocation protocol. |
| Exact aggregate netting: `src/layer2_cow/netting.py`; `tests/test_testnet_settlement.py` | Reuse invariant ideas; adapt algorithm | `Decimal` is used for gross buy/sell totals, internal match, residuals, midpoint clearing price and conservation invariants. | It nets aggregate sides; it does not allocate individual fills across three participants or choose per-intent partial fills. Decimal still must be converted to integer token units with explicit divisibility checks. |
| Real proof abstraction and worker: `src/privacy/proof_provider.py`, `src/privacy/ezkl_worker.py`, `src/privacy/ezkl_worker_client.py`, `src/privacy/ezkl_worker_protocol.py`, `src/privacy/zk_model.py`; `tests/test_proof_provider.py`, `tests/test_ezkl_worker.py`, `tests/integration/test_ezkl_real.py` | Adapt behind a new branch-local proof-gate adapter | `ProofRequest`, `ProofReceipt` and `VerificationContext` carry and application-check task/order, witness commitment, receipt public-input tuple, versions, nonce and expiry. EZKL runs in an isolated subprocess and fails closed on worker errors. Real integration test is separately marked. | These receipt/context fields are not automatically EZKL public inputs: prove receives prices; verify checks proof bytes against the manifest bundle. Current circuit proves the Bollinger relation, not intent authorization, Poseidon witness, matching or batch. Public inputs/outputs limit privacy. The SC gate must extract verified output and separately check the signed intent. |
| Existing fixture negotiation proof: `src/private_negotiation/proofs.py`, `docs/ZK_NEGOTIATION_PROOF_BOUNDARY.md`, `tests/test_private_negotiation.py` | Do not use for the real-proof demonstration | It explicitly reports FIXTURE/SIMULATED and no ZK property; its booleans and digest detect fixture tampering only. | It cannot satisfy C as a genuine ZK result. Keep it out of the demo-testnet acceptance path. |
| Runtime approval/HITL: `src/agent_runtime/runtime.py`, `src/agent_runtime/store.py`, `src/crypto_governance/approval.py`, `src/crypto_governance/signatures.py`, `docs/SIGNED_APPROVALS.md`, `docs/RUNTIME_AND_HITL.md`; `tests/test_crypto_governance.py`, `tests/test_execution_lifecycle.py` | Reuse concepts, not execution wiring | Existing approval binds intent digest, version, signer, nonce and expiry; proof verification precedes Layer 2 intent registration. HITL and approval transitions are persistent and audited. | The runtime is an operator/HITL flow, not three independent browser wallets. For the course DApp, each wallet must authorize its own intent and its exact allocation. Do not make the central operator key a substitute for user consent. |
| Existing mock execution evidence: `src/layer3_stealth/worker.py`, `src/layer2_cow/db.py` (`ExecutionReceiptRow`), `tests/test_execution_lifecycle.py`, `docs/EXECUTION_LIFECYCLE.md` | Reuse audit vocabulary only | `ExecutionReceiptRow` is a durable idempotency receipt for a Mock Router slice; tests cover crash recovery and idempotency. | It is not an EVM transaction receipt. New on-chain evidence must use an explicitly named `ChainExecutionReceipt` / `OnchainBatchReceipt`, never relabel the mock receipt. |
| Existing operator frontend: `frontend/src/pages/OperatorPages.tsx`, `frontend/src/PrivateNegotiation.tsx`, `frontend/src/api.ts`, `frontend/src/app/router.ts`, `frontend/src/app/AppShell.tsx`; `frontend/src/*test*` | Adapt shell/navigation and display components; add isolated page | React/Vite shell has operator coordination, private negotiation, testnet status, Etherscan link, and API client types. The current displayed coordination/testnet route is backend-led. | No MetaMask connector, wallet account switching, wallet-signed intent/batch UI, or three-user order book is evidenced. Add a dedicated route and isolated components; never make the UI the source of matching truth. |
| Test assets: `contracts/src/MockBTC.sol`, `contracts/src/MockUSDC.sol`; `contracts/scripts/deploy-sepolia.mjs` | Reuse asset definitions/deployment patterns | tBTC has 8 decimals and tUSDC 6; contracts are test tokens. Sepolia script validates network, role addresses, balances and runtime code digest. | Existing script provisions buyer/seller roles. A three-user batch needs three funded wallets and a batch contract deployment record; test-token amounts and faucets must be confirmed. |

The existing `/netting`, `/private-negotiation`, strategic arena, Runtime,
Mock Router and V1 testnet settlement remain unchanged. The new work is an
isolated SC6113 product path.

## 2. Smallest credible demonstration

**Pair:** tBTC / tUSDC on Sepolia. **Roles:** Alice (buyer 1), Ben (buyer 2),
Carol (seller), one backend/matcher/proof operator and public-chain observers.
Each person controls a separate MetaMask account. These tokens have no real
value. For the demo the contract transfers tokens directly between users via
exact ERC-20 allowances; it does not accept deposits or hold user balances.

One batch contains these three signed intents (amounts in BTC, limit price in
USDC per BTC):

| User | Side | Quantity | Limit | Example result at 64,500 USDC/BTC |
|---|---:|---:|---:|---:|
| Alice | BUY | 6.00000000 | 66,000 | 4.80000000 BTC, pays 309,600 tUSDC |
| Ben | BUY | 4.00000000 | 65,000 | 3.20000000 BTC, pays 206,400 tUSDC |
| Carol | SELL | 8.00000000 | 64,000 | sells 8.00000000 BTC, receives 516,000 tUSDC |

At candidate prices, volume is 8 BTC at 64,000 and 65,000, and 6 BTC at
66,000. The maximizing interval is [64,000, 65,000], so the specified midpoint
rule gives 64,500. All orders are eligible; sellers are supply-constrained and
fill fully. Buyers are prorated 6:4, giving 4.8 and 3.2 BTC. Alice has 1.2 BTC
and Ben 0.8 BTC unfilled. This demonstrates three users, a single batch,
partial fills, residual quantities and one on-chain settlement. No residual
automatically routes elsewhere.

Demo screens and transactions:

1. **Connect / Explain** — chain, test-asset warning, connected account and
   role. Connect Alice, Ben and Carol in turn; no seed phrase/private key is
   requested by the app.
2. **Create Intent** — pair, side, quantity, limit, validity deadline,
   constraint/proof status and “Sign intent” MetaMask prompt. This is an
   off-chain EIP-712 signature; it is not a transaction and costs no gas.
3. **Batch Preview** — all three accepted intent IDs, proof status and
   commitment, deterministic clearing price, per-user fill and residual,
   integer token amounts, batch digest and expiry. This step is off-chain.
4. **Authorize Allocation** — each participant reviews their exact fill and
   signs the same batch digest (EIP-712). The UI labels the signer and
   allocation. If allowance is inadequate, that user submits a bounded ERC-20
   `approve` transaction, limited to their exact owed asset amount.
5. **Settle** — one participant submits `settleBatch` through MetaMask; one
   Sepolia transaction executes every fill atomically. The UI shows pending,
   confirmed/reverted, tx hash, block and explorer link.
6. **History / Exit** — batch, intent/fill/proof IDs, tx, final balances and
   residuals. Unused tokens never left the user wallet; remaining allowances
   may be revoked using token `approve(spender, 0)`.

## 3. Boundaries and data flow

```mermaid
flowchart LR
  W[Three user browsers + MetaMask] -->|EIP-712 intent signature| A[Branch API]
  A -->|proof request / receipt| Z[Proof Provider -> isolated EZKL worker]
  A --> M[Deterministic integer batch matcher]
  Z -->|valid result bound to intent| A
  M -->|batch + fills + digest| W
  W -->|EIP-712 allocation signatures| A
  A -->|batch permit signed by service key| W
  W -->|approve exact allowance, settleBatch| C[Batch DvP Solidity contract]
  C -->|ERC-20 transferFrom per fill + event| T[tBTC / tUSDC]
  C -->|receipt and logs| A
  A --> H[Durable audit/history]
```

**Browser / MetaMask:** renders server-issued canonical intent and allocation,
checks expected chain/account, signs typed data, submits exact token allowance
and the settlement transaction. It never invents a match or holds a user key.

**Backend:** validates signatures and input bounds; stores intent/version,
proof references, batch snapshot, state transitions and audit log; asks the
existing provider to verify; computes and re-computes the deterministic match;
collects user allocation signatures; signs a short-lived batch permit only
after every required gate; reads and reconciles EVM receipts. The backend is
trusted for availability and its permit key is a security boundary.

**Proof component:** the configured real EZKL provider proves the configured
Bollinger computation for the public price inputs/outputs accepted by that
artifact. The current provider checks receipt metadata against an application
`VerificationContext`, but those fields are not all inputs to the EZKL proof.
The SC6113 path must separately extract/check the verified circuit output and
compare it with the user-signed intent; it must not describe receipt metadata
as circuit binding. Fixture/Mock providers may be used in unit tests only, not
labelled or accepted as a real demo proof.

**Matcher:** accepts only verified, unexpired, correctly signed intents in the
same pair/epoch; produces a canonical ordered fill list, integer amounts and
batch digest. The contract does not run this matching algorithm. User and
service signatures attest to the exact output; public observers can recompute
it from the published batch.

**Solidity:** verifies chain/contract domain through EIP-712, allowlisted
service permit signer, all participant allocation signatures, plan deadline,
nonce/replay state, token addresses, nonzero bounded fill rows and aggregate
amounts; then pulls and transfers every token leg. Contract does not verify an
EZKL proof. Every transfer and event is in one transaction, so a failing leg
reverts the complete batch.

Off-chain only: intent submission/signature, proof generation/verification,
matching, preview, user allocation signatures, API persistence. On-chain:
each optional ERC-20 approval (if needed), one atomic `settleBatch` transaction,
and any optional allowance revocation. An EIP-712 signature by itself is not a
transaction and cannot move tokens.

## 4. Objects, digest linkage and states

Canonical serialization must be versioned, domain-separated and covered by
cross-language Python/TypeScript/Solidity test vectors. Hashes use keccak256 of
ABI/canonical typed fields; no floats, ambiguous JSON formatting, display
strings or Python object hashes enter signed digests.

| Object | Minimum fields | State / transition |
|---|---|---|
| `Intent` | `intentId` (bytes32), `owner`, `pairId`, `side`, `quantityBase` (base-token atoms), `limitPriceTicks`, `priceScale`, `nonce`, `createdAt`, `deadline`, `proofPolicy`, `constraintHash`, `intentDigest`, `walletSignature` | `DRAFT -> SIGNED -> PROOF_PENDING -> ACCEPTED`; `PROOF_FAILED`, `EXPIRED`, `CANCELLED`, `REJECTED` are terminal for that version. A correction creates a new intent ID or version and fresh nonce. |
| `ProofReceipt` | `proofReceiptId`, `intentId`, `intentDigest`, `witnessCommitment`, `proofDigest`, `provider`, `modelVersion`, `circuitVersion`, `publicInputsDigest`, `nonce`, `issuedAt`, `expiresAt`, `verified=true` (backend result only), `providerResultDigest` | `PENDING -> VERIFIED` or `FAILED`; `VERIFIED -> EXPIRED`. `verified` is persisted evidence, not proof by itself. Real mode requires verifiable proof material/reference and successful provider verification. |
| `Batch` | `batchId`, `pairId`, `epoch`, sorted `intentIds`, `intentDigestsRoot`, `matcherVersion`, `clearingPriceTicks`, `totalBaseAtoms`, `fillsRoot`, `proofReceiptsRoot`, `createdAt`, `deadline`, `batchDigest`, optional `servicePermit` | `COLLECTING -> MATCHED -> AWAITING_USER_AUTH -> READY -> SUBMITTED -> CONFIRMED`; alternate `NO_CROSS`, `AUTH_EXPIRED`, `REJECTED`, `REVERTED`, `CANCELLED`. A modified batch is a new ID/digest. |
| `Fill` | `fillId`, `batchId`, `intentId`, `owner`, `side`, `quantityBase`, `priceTicks`, `quoteAmountAtoms`, `fillIndex` | `PROPOSED -> AUTHORIZED -> SETTLED`; remainder is separately derived as original minus aggregate fills. A user can reject; no fill is transferred before chain execution. |
| `Settlement` | `settlementId` (= batch ID or unique derived ID), `batchDigest`, `fillsRoot`, `chainId`, `contractAddress`, `permitDigest`, `txHash`, `submittedAt`, `confirmedBlock`, `status` | `READY -> SUBMITTED -> CONFIRMED`; `REVERTED` or `UNKNOWN_PENDING` requires chain lookup before retry. Never mark settled merely because RPC accepted a transaction. |
| `ExecutionReceipt` | Use distinct `OnchainBatchReceipt`: `txHash`, `chainId`, `contractAddress`, `blockNumber`, `blockHash`, `logIndex`, `batchId`, `batchDigest`, `fillsRoot`, `eventDigest`, `confirmations`, `reconciledAt` | Created only after canonical event, digest and all expected balance deltas reconcile. Existing `ExecutionReceiptRow` remains the Mock Router receipt and is not this object. |

**Identity chain:** `intentId = keccak256(owner, clientNonce, pair, schemaVersion)`;
`intentDigest` hashes all signed intent terms and its EIP-712 domain. The
existing proof request may carry `order_id=intentId` and a witness commitment,
but Phase 2A established that these are application metadata, not current
circuit public inputs. The SC gate separately verifies the actual proof output,
then checks the signed intent fields against that output and records both
checks.
`batchId` is unique and its digest commits to ordered intent digests, proof
receipt digests, matcher version, clearing price, ordered fills, totals and
deadline. Each fill references one intent. Each user's allocation signature
commits to `batchDigest` plus that user's aggregate side/amount limits and
nonce. `fillsRoot` is included in the service permit. The contract checks all
three signature classes and executes only the committed fill array. A proof
cannot silently be swapped between intents, nor a signed allocation moved to
another batch/chain/contract.

## 5. Matching and precision

The matcher accepts one configured pair per batch, positive quantities within
token decimals, a finite integer limit price, and non-expired intents. BUY is
eligible when limit >= clearing price; SELL when limit <= clearing price.
Candidate prices are unique submitted limits. At each candidate `p`,
`demand(p)=sum(buy quantity where limit>=p)` and
`supply(p)=sum(sell quantity where limit<=p)`; volume is `min(demand,supply)`.
Choose maximum volume. If several candidate prices tie, clear at the midpoint
between the lowest and highest maximizing candidate. This rule is transparent
and deterministic, but does not claim strategic optimality or market fairness.

Allocate each side pro-rata among eligible orders when oversubscribed. Convert
the exact rational pro-rata allocations to base-token atoms using largest
remainder: floor each rational allocation, distribute remaining atoms by
descending fractional remainder, then ascending `intentId` as tie-break. The
sum of buyer fills must equal the sum of seller fills exactly. If the maximum
volume is zero, produce `NO_CROSS`, no settlement permit and no token movement.
Minimum-fill/all-or-none orders are excluded in this first version; all intents
are partial-fill eligible.

Represent quantity as integer base-token atoms (tBTC 1e8) and price as integer
USDC micro-units per whole BTC (tUSDC 1e6). A fill quote amount is
`quantityBaseAtoms * priceQuoteAtomsPerWholeBase / 1e8` and must divide exactly;
otherwise the matcher rejects the batch or uses a declared finer price tick
that makes it exact. All multiplication uses checked 256-bit range bounds in
the contract. For the demo 64,500 USDC/BTC is exact: 4.8 BTC = 309,600 tUSDC;
3.2 BTC = 206,400 tUSDC. No floats are used in matching, signatures, transfer
amounts or balance reconciliation. `BatchAuctionEngine` is not reused for
financial amounts because it uses Float64.

## 6. Authorization and settlement safety

Each user signs **both** stages:

1. Intent EIP-712 authorization: owner, intent ID, pair/token addresses, side,
   integer quantity, limit, proof-policy/constraint hash, nonce and expiry.
   This authorizes inclusion in a compatible batch, not a guaranteed trade.
2. Final allocation EIP-712 authorization: batch ID/digest, that user's exact
   filled amount, total quote amount, fill root/leaf commitment, residual,
   token addresses, user nonce and short expiry. A changed price, fill, batch,
   proof root, token or deadline requires fresh signatures.

Anyone may submit the final settlement transaction, but only after the
contract verifies the allowlisted service permit and all affected users'
original intent signatures and allocation signatures. The batch call includes
each full signed intent (or an equivalent typed authorization sufficient for
on-chain recovery), allowing the contract to check owner, bounds, intent nonce
and digest instead of trusting the backend's claim that an intent was signed.
For this course version, users grant the contract exact
`approve` allowances only for their due token amounts. The contract verifies
nonzero amounts, each user's aggregate debit does not exceed signed allocation
or their intent, each fill has opposite buyer/seller roles, quote/base
conservation, unique batch ID/nonces, deadline and configured token pair.
There is no owner/admin function that can pull arbitrary funds. Use
SafeERC20/ReentrancyGuard and mark batch/nonces before transfers; revert rolls
all state/transfer/event effects back if any balance or allowance is
insufficient.

Replay barriers: EIP-712 `chainId` and `verifyingContract`; protocol name and
version; unique `batchId`/`batchDigest`; per-user allocation nonce; consumed
intent nonce; deadline. The backend rejects reused intent nonces at admission;
the contract also consumes each included intent nonce and a separate allocation
nonce for each signer, and checks `processedBatch[batchId]`. The allocation
authorization commits to that user's intent digest(s), so final permission
cannot be detached from those intents. The service permit signs
`batchDigest`, `fillsRoot`, `proofReceiptsRoot`, `chainId`, contract, permit
nonce, issued-at and deadline. Signing keys are not in the browser or API
database; rotate/disable signer operationally. Permit signer is a trusted
attestor, not a ZK verifier contract.

The transaction is all-or-nothing. If one ERC-20 transfer fails, all earlier
transfers in the batch revert. A failed transaction consumes no contract
nonces/processed marker; clients must query chain state before resubmitting
after ambiguous RPC timeout. This design has no deposit and no contract-held
user funds, so unused/residual tokens stay in their wallets. Users can cancel
an unsubmitted intent by signed cancellation or expiry; after execution, they
retain unfilled token balance and may revoke allowance. Exact approvals avoid
leaving broad standing allowances. Future research may add pull-based escrow
only if the course rubric specifically demands a custody/withdrawal function.

## 7. Proof gate: what is and is not verified

The repository's real EZKL model is a branchless Bollinger classifier over a
20-price window (`src/privacy/zk_model.py`): it computes middle/upper/lower
bands, bandwidth and output signal HOLD/BUY/SELL. The worker runs setup/prove/
verify operations in an isolated process (`src/privacy/ezkl_worker.py`).
`EZKLProofProvider.prove` sends only `prover_inputs["prices"]` to that worker;
the receipt's `public_inputs` and `witness_commitment` are copied separately.
The worker VERIFY call checks proof bytes against the manifest settings/VK/SRS
and does not receive those receipt fields. `_BoundProvider` compares receipt
task/order, witness commitment, `public_inputs`, versions, nonce and expiry to
an application `VerificationContext`; this is an application metadata check,
not an EZKL constraint. `public_input_schema_version=poseidon-fields-v2` in
the manifest does not change that wiring. Existing docs
(`docs/ZK_NEGOTIATION_PROOF_BOUNDARY.md`, `docs/freeze/FINAL_OFFCHAIN_V2_FREEZE.md`)
also say the Poseidon commitment is not constrained inside this circuit.

**Chosen simple constraint:** “For the 20 supplied fixed-point price values,
the configured Bollinger circuit's public output signal is BUY/SELL/HOLD as
claimed by this intent.” For a BUY intent, the public signal must be BUY; for a
SELL intent it must be SELL. HOLD cannot authorize a trade. This is a
strategy-signal consistency gate only; it does not prove the user owns funds,
that their limit/quantity is safe, that matching is fair, or that the chosen
price series is authentic. Inputs and outputs are public in this existing
circuit, so the demo must not claim hidden price history.

The current path does **not** prove this as one intent-bound theorem. Phase 2
may reuse the current artifact for a real signal proof, provided the service
verifies the proof and decodes its public signal against the exact artifact.
Then separate application code must check the user-signed intent fields and
bind both evidence digests into the service permit. A matching
`order_id=intentId`, witness commitment or `public_inputs` value in a receipt
alone is not cryptographic binding; the Phase 2A counterexample demonstrates
that these metadata values can be re-associated while the same EZKL proof
still verifies. Never upgrade a fixture, API boolean or receipt metadata to a
real proof-to-intent binding.
Cryptographically constraining the intent digest inside a future circuit is research, outside the minimum SC6113 gate.

**Phase 2A correction to the proposal above:** the configured real artifact
exposes 20 public inputs and 5 public outputs (signal, upper, middle, lower,
bandwidth). A genuine BUY proof returned signal `1`. This establishes a
Bollinger signal computation only. The same valid proof was accepted after
receipt and expected-context `order_id`, witness commitment and `public_inputs`
were changed together; changing receipt fields alone was rejected by the
application context before EZKL verification. Side, amount and claimed-signal
metadata are not provider-checked. Therefore the viable MVP gate is two
records/checks: verified EZKL proof digest plus its parsed public signal; and a
separate service check over the user-signed intent digest/side/amount/limit.
The service permit must commit to both evidence digests and the final batch
hash. This is not cryptographic proof-to-intent binding; the service is trusted
to perform that comparison. Phase 2A details and evidence are in
`docs/sc6113/PHASE2A_EZKL_FEASIBILITY.md`.

After every accepted intent has a valid real provider result, users approve
the final fills and the backend issues a short-lived EIP-712 **batch permit**
that binds batch/fills/proof roots. Contract verifies only this permit's
signature, domain, expiry and digest plus the user signatures. It does **not**
verify the EZKL proof. This is “off-chain proof verification followed by
service-issued settlement permission,” not “on-chain ZK verification.” If the
permit key/service is compromised, an attacker could authorize a fabricated
batch consistent with whatever user signatures it has collected; user
allocation signatures and token allowances still bound transfers, and the
attacker cannot forge those user signatures. If users sign exact batch fills
without independently checking the preview, they may still authorize an
undesired trade. Compromise of EZKL/verifier artifacts or an unsound circuit
can yield a false gate; the contract will not detect that.

## 8. Privacy and trust boundary

| Observer | Before matching | After a transaction is submitted | After settlement |
|---|---|---|---|
| Ordinary chain observer | Wallet addresses and prior token balances/allowances; signed off-chain intent/proof contents are not on-chain unless leaked. | Sender, target contract, calldata (intent/user IDs, fills, amounts, tokens, roots/signatures), gas, timing and mempool presence are visible. | Settlement event and all transfer amounts/addresses, block/time, tx graph and balances are public. Commitments hide preimage only if high-entropy/domain-separated and preimages are not later disclosed. |
| Backend | Full submitted intents, signers, order quantities/limits, proof references/public IO, batch and audit timestamps. | Full transaction plan, signatures and tx hash/status. | Full history and confirmation/reconciliation results. |
| Matcher/operator | Same order data required to compute clearing and fills; sees user/session network metadata. | Same batch plus public mempool/chain data. | Same data plus public settlement. Operator is not blind to matching. |

This is private only in the limited sense that signed intents and matching
preview are off-chain until publication; it is **not anonymous, confidential
from the backend, or a dark pool**. Wallet approvals and transaction calldata
leak balances/allowances, counterparties, size, price and timing. A commitment
does not conceal its value after the corresponding public event or leaked
preimage. No privacy of public Bollinger circuit inputs is claimed.

## 9. Failure, recovery and exit behavior

| Failure | State/result | Funds and recovery |
|---|---|---|
| Invalid/rejected/expired proof | Intent `PROOF_FAILED`/`EXPIRED`; batch excludes it or is recomputed as a new digest. | No allowance or token movement; never issue batch permit. Preserve provider error code and proof digest for audit, not proof secret. |
| User rejects MetaMask intent/allocation signature | Intent `REJECTED` or batch `AWAITING_USER_AUTH`; after deadline `AUTH_EXPIRED`. | No transfer. Recompute with an explicit new batch excluding the user; other users must sign new digest. |
| User rejects token approval/settlement tx | Batch remains `READY` or `SUBMITTED` only if tx was broadcast; if wallet rejected before broadcast record `USER_REJECTED`. | No transfer. Permit/signatures expire; can retry only after chain lookup and valid deadline, otherwise reauthorize a new batch. |
| Matcher produces no crossing/invalid allocation | `NO_CROSS` or `MATCH_REJECTED`; no permit. | No token movement. Keep deterministic input/result digests and reason. |
| Batch submission reverts (including insufficient balance/allowance) | `REVERTED` after canonical failed tx, or `UNKNOWN_PENDING` while receipt is unknown. | EVM atomic rollback preserves all balances and replay state. Correct balance/approval and produce fresh short-lived user/permit authorization if expired. Do not mutate an already signed batch. |
| Duplicate API request / settlement submit | API idempotency key returns same intent/batch/job; contract rejects processed batch/nonces. | Query chain by batch ID/digest and tx hash before retry. An on-chain replay reverts without transfers. |
| Backend restart | Persist intent versions, proof metadata, batch snapshot, signatures, permit digest, outbox/tx hash, attempts and audit rows before broadcast. | On startup, reconcile each `SUBMITTED`/`UNKNOWN_PENDING` job by tx hash and batch event before a rebroadcast. Expired jobs remain expired; no new signature is inferred. |
| User wants to exit | Cancel signed but unbatched intent; expire/revoke unused allowance. | No escrow exists, so unfilled funds remain in wallet. A settled user cannot reverse confirmed transfer; chain finality/history are shown. |

## 10. Interface sketches (no implementation in Phase 1)

**Separate Solidity V2 contract** (illustrative field names; ABI fixed in Phase 2):

```text
function settleBatch(BatchPlan calldata plan,
  IntentAuthorization[] calldata signedIntents,
  AllocationAuthorization[] calldata userAuthorizations,
  ServicePermit calldata permit) external nonReentrant;
function hashBatch(BatchPlan calldata plan) external view returns (bytes32);
function cancelIntent(bytes32 intentId, uint256 nonce, uint256 deadline,
  bytes calldata ownerSignature) external;
function processedBatch(bytes32 batchId) external view returns (bool);
function usedNonce(address owner, uint256 nonce) external view returns (bool);
event BatchSettled(bytes32 indexed batchId, bytes32 indexed batchDigest,
  bytes32 fillsRoot, bytes32 proofReceiptsRoot, uint256 fillCount);
event FillSettled(bytes32 indexed batchId, bytes32 indexed intentId,
  address indexed owner, address counterparty, uint8 side,
  uint256 quantityBase, uint256 quoteAmount);
event IntentCancelled(bytes32 indexed intentId, address indexed owner,
  uint256 nonce);
```

The plan carries `chainId`, token pair, ordered user/fill arrays or a fully
reconstructible fill array, roots/digests, matcher version, nonce/deadline and
permit fields. For a course-size cap, require 3–8 intents and bounded fills
(e.g. maximum 16) to cap calldata/gas. Validate input array lengths and every
participant's authorized debit. No arbitrary token address or admin withdrawal.

**Backend API:**

```text
POST /api/sc6113/intents                 { pair, side, quantity, limit, deadline, constraint }
POST /api/sc6113/intents/{id}/signature  { intentDigest, signature }
POST /api/sc6113/intents/{id}/proof      { witnessRef or supported proof request }
GET  /api/sc6113/intents/{id}
POST /api/sc6113/batches                 { pair, intentIds, idempotencyKey }
GET  /api/sc6113/batches/{batchId}
POST /api/sc6113/batches/{id}/authorize  { owner, batchDigest, allocationSignature }
POST /api/sc6113/batches/{id}/permit     { service-side issuance; never accepts private key }
POST /api/sc6113/batches/{id}/submitted  { txHash }
POST /api/sc6113/batches/{id}/reconcile  { txHash? }
GET  /api/sc6113/history?owner=...
POST /api/sc6113/intents/{id}/cancel     { nonce, signature }
```

Never accept private keys over an API. The browser should normally submit the
transaction directly and report the transaction hash; backend validation of
that hash is not proof until RPC receipt/event reconciliation succeeds.

**Frontend additions:** isolated `/sc6113` route with `WalletConnectPanel`,
`IntentForm`, `ProofStatusCard`, `BatchOrderBook`, `AllocationReview`,
`AllowanceAndSettle`, `BatchStatusTimeline`, `SettlementHistory` and
`PrivacyDisclosure`. Show active account/chain on every signature screen,
exact integer/token decimals, unfilled amount and expiry. Do not modify current
operator coordination or private-negotiation routes.

## 11. Verification and coursework evidence plan

| SC6113 evidence category | Demonstration / artifact | Acceptance condition |
|---|---|---|
| Solidity and token handling | V2 contract + unit tests on local EVM, then Sepolia deployment | Three distinct intents, one batch, all fills in one tx; balances match exact integer plan; no administrator arbitrary transfer. |
| MetaMask / wallet interaction | Screenshots/video of three account signatures, exact allowance and settlement prompt | App rejects wrong chain/account; rejected signature changes no balance; account private keys never reach backend. |
| Matching / core finance | Preview and backend determinism tests | Fixture scenario gives price 64,500, fills 4.8/3.2/8, residual 1.2/0.8; repeat on same canonical inputs yields same digest. |
| Verification / C | Real EZKL provider integration report and receipt panel | Valid configured real proof passes; proof bytes/public-output tampering fails; separate application code rejects side/amount/digest inconsistent with the signed intent. Do not expect provider metadata alone to reject a re-bound ID. UI identifies off-chain verifier/service-permit architecture; no fixture labelled ZK. |
| Backend / persistence | API, DB state history and crash/reconcile tests | Idempotency and restart do not create a second settlement; receipt is confirmed only after event and balances reconcile. |
| Web UI / errors / audit | Intent, preview, history, privacy disclosure and failure screenshots | Every required negative path has stable status/reason, no false success, no unintended token delta. |

**Phase 2–5 required tests:**

1. Solidity: happy-path multi-user batch; wrong/missing user signature; wrong
   permit signer; mutation of any signed field/root; wrong chain/contract;
   expiry; replayed batch and user nonce; duplicate fill; fill/debit over
   signed intent; non-conserving amounts; insufficient tBTC/tUSDC balance or
   allowance; malicious/reverting token; atomic rollback; reentrancy attempt.
2. Matcher: 3+ users, ties, no cross, limit-ineligible orders, partial fills,
   exact divisibility, largest-remainder tie order, overflows/bounds, repeatable
   root, decimal rejection. Use integer/rational oracle tests, not float tests.
3. Proof: real EZKL success and negative proof; wrong order/intent hash,
   signal mismatch, altered public input, wrong circuit/model version, reused
   nonce, expired receipt, worker timeout/panic, missing/mismatched artifacts.
   Test profile fixtures must be clearly marked and forbidden for demo gate.
4. API/recovery: idempotent intent/batch creation, user rejection/timeout,
   submitted tx restart, dropped/unknown tx reconcile, duplicate submit, failed
   balance check and no-cross handling; verify audit ordering and state rules.
5. Browser: wrong chain, account switch between review/sign, user declines,
   approval declined, settlement pending/reverted/confirmed, explorer link and
   residual display. Confirm no UI reports confirmation from wallet submission
   alone.

**Screenshots:** (1) connected test wallet and asset notice; (2) three accepted
intents with proof badges and limits; (3) batch preview with deterministic
fills/residuals; (4) MetaMask final allocation prompt; (5) Sepolia approval and
settlement transaction with explorer; (6) history and reconciled balance; (7)
proof failure; (8) rejected/expired authorization or insufficient balance;
(9) replay/failed attempt audit state. Never expose seed phrases.

**5–8 minute video:** 0:00–0:40 explain scope and non-custodial test assets;
0:40–1:40 connect three accounts and submit/sign intents; 1:40–2:35 show proof
gate and honest boundary; 2:35–3:30 show matching and partial allocation;
3:30–4:40 obtain three allocation signatures/approval and settle; 4:40–5:30
verify explorer event/history; 5:30–6:30 demonstrate one failure and unchanged
balances; remaining time summarize limitations. Target ~6 minutes.

**5–8 page report:** 1) objective/rubric mapping; 2) architecture and trust
boundary; 3) objects/matching and numerical example; 4) Solidity authorization,
atomicity and tests; 5) EZKL proof scope and permit distinction; 6) UI/workflow
and screenshots; 7) failure/recovery/privacy limitations; 8) results,
reproducibility and future work. Target 7 pages excluding references/appendix
if the course page-count convention permits.

## 12. Risks, decisions and implementation sequence

Most likely blockers, ordered by resolution:

1. **EZKL proposition/artifact mismatch.** First inspect the configured
   manifest/public input schema and run a real integration proof; establish
   that the signal output can be checked against the exact intent digest. If
   not, adapt the model/artifact as explicit work before calling C complete.
2. **Multi-party EVM gas and ABI complexity.** Freeze a bounded 3–8 participant
   plan schema, fill cap and exact integer digest test vectors before writing
   Solidity. Keep V1 untouched; start with the three-intent happy-path unit
   fixture and atomic rollback tests.
3. **MetaMask authorization design.** Implement typed-data parity across
   Python/TypeScript/Solidity and account/chain-switch handling before building
   UI polish. Separate intent signature from final allocation signature.
4. **Testnet access and funded roles.** Verify Sepolia RPC, deployment account,
   faucet tBTC/tUSDC, and three independent MetaMask accounts before demo
   scheduling. Do not substitute screenshots of local Ganache for public-chain
   evidence.
5. **Old float-based matchers and existing data paths.** Build an isolated
   integer matcher and API schema; do not feed `BatchAuctionEngine` Float64
   output into signed token plans or alter Layer 2/Runtime production flow.

**Phase 2–5 must-do:** isolated integer matcher/core schemas and test vectors;
separate multi-user contract plus local atomic/replay tests; batch-aware
backend/persistence and proof adapter; MetaMask intent/allocation UI and
Sepolia deployment; negative tests, screenshots, video and report. Run a
real-EZKL feasibility spike first within Phase 2, and make the implementation
branch fail closed if that spike is unavailable.

**Later research:** on-chain verification of EZKL proofs; a circuit that
cryptographically constrains Poseidon intent commitments and batch allocation;
private matching/MPC/TEE; escrow and withdrawal contract; non-test assets;
auction fairness/anti-manipulation; generalized market pairs, L2 deployment,
gas optimization, MEV protection and distributed worker operation. None is
claimed in the course MVP.

## 13. Decisions still requiring owner input

Implementation can proceed with the following defaults: Sepolia, tBTC/tUSDC,
non-custodial exact approvals, two-sided EIP-712 consent, integer midpoint
auction, real-EZKL-only demo gate, and backend-signed batch permit. Please
decide before Phase 2 whether the course environment permits a **trusted
off-chain verifier/service permit** (the recommended deliverable), or whether
the rubric/instructor expects a contract to verify ZK proofs directly. Direct
on-chain proof verification materially changes circuit, verifier deployment,
gas and scope; it is not implemented by the existing stack. Also confirm the
required token faucet/account setup if the course has a mandated network/token
set. No decision is needed to review this Phase 1 design.
