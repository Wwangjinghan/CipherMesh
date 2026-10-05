# SC6113 Phase 2C — V2 atomic batch settlement

Status: local-EVM implementation on the isolated SC6113 branch. This is a
course-testnet prototype, not an audited or deployed contract. The protocol
schema includes the Phase 2C amendments `IntentCheckV2.policyHash` and
`BatchPermitV2.verifierEpoch`, plus the Phase 3A addition
`BatchPermitV2.policyHash`; see [`PHASE2B_PROTOCOL.md`](PHASE2B_PROTOCOL.md).
The canonical digest vector was regenerated and TypeScript/Python/Solidity
vector suites remain the encoding authority.

## Implemented boundary

`contracts/src/CipherMeshBatchSettlementV2.sol` is a separate contract. V1
source and behavior are unchanged. The contract accepts only a fixed base and
quote ERC-20 address selected at construction. It does not custody deposits or
provide arbitrary withdrawal methods: each fill pulls the exact signed debit
from the user's wallet through `transferFrom`, then directly transfers the
counter-asset to the counterparty. Users can revoke remaining allowance at the
token contract.

The bounded implementation accepts 3–8 intents and 1–16 fills, requires at
least two BUY orders and one SELL order, allows one intent per wallet in a
batch, and supports one fixed token pair. Batch lifetime is at most one hour;
allocation and permit deadlines can extend no more than 15 minutes past batch
deadline. Fill price must equal the batch clearing price, each quote amount is
exactly `baseAtoms * priceAtomsPerBaseAtom`, both sides conserve base and quote,
and cumulative fill per intent cannot exceed its signed quantity. Buy orders
must satisfy `price <= limit`; sells must satisfy `price >= limit`. Pay caps and
receive floors are checked from actual per-user aggregate allocations.

All values are integer minimum token units. The demonstrated case is 6 BTC and
4 BTC buy orders against an 8 BTC sell order at 64,500 USDC/BTC. With 8-decimal
tBTC and 6-decimal tUSDC, price is 645 quote atoms per base atom. The two buyers
receive 4.8 BTC / 3.2 BTC, paying 309,600 USDC / 206,400 USDC; the seller
receives 516,000,000,000 tUSDC atoms, or 516,000 tUSDC at six decimals. Both buyers are partially filled because each submitted
quantity is strictly greater than its allocation. The final 2 BTC of aggregate
buy demand remains unfilled and stays in the buyers' wallets.

## Authorization and replay lifecycle

The EIP-712 domain is `CipherMeshSC6113`, version `2`, runtime `chainId` and
`address(this)`. It cannot validate a V1 signature or a signature for another
chain/contract. Users sign the complete `IntentV2` terms before the service
accepts an order and separately sign `UserAllocationApprovalV2` after the
batch and their exact aggregate fill allocation are fixed. The service signs
`BatchPermitV2` over `batchHash`, proof/check roots, configured service policy
bundle hash, its nonce, issue/deadline, and current verifier epoch. The contract recomputes intent digests, evidence
and check leaf roots, fill root, batch hash and per-wallet allocation roots;
all submitted rows must match those commitments.

Intent nonce and allocation nonce are owner-scoped and consumed on successful
settlement. A signed intent can be included in only one successful batch. A
partially filled order's remainder is not reusable under that signature; the
user must submit and sign a new intent with a fresh nonce if they want to
re-enter. The service permit nonce is scoped to the active signer. `batchId`
cannot be successfully settled twice. Any user can cancel an unused intent
nonce or allocation nonce on-chain with `cancelIntentNonce` or
`cancelAllocationNonce`; expiration also makes authorization unusable.

The owner changes or revokes the trusted verifier using
`setVerifierSigner(address)`. Each change increments `verifierEpoch`, so a
previous unexpired permit remains invalid even if the old key is later
reinstalled. Setting zero disables settlement until a new verifier is set.
The contract owner is a trust root and must be protected; ownership transfer
uses OpenZeppelin `Ownable`.

Settlement marks batch and nonces before external token calls and uses
`nonReentrant`, OpenZeppelin `SafeERC20`, and exact sender/recipient balance
delta checks. Any signature/business check or token transfer failure reverts
the entire EVM transaction, including earlier transfers and replay-state
writes. An allowance greater than the trade amount is not a spending cap: the
contract derives each transfer amount from signed fills and consumes only that
exact amount.

## Proof and service trust boundary

`ProofEvidenceV2` leaves commit the proof digest, manifest/circuit/model
identity, public-instance digest, decoded signal, verifier build/record and
time bounds. `IntentCheckV2` leaves commit the exact user intent digest, signer,
signal/side, quantity, limit, nonce, deadline and policy identifiers. The
contract checks that each check references the matching signed intent and
evidence, and that its signal/side and fields agree with the intent.

The contract does **not** inspect proof bytes, execute EZKL, authenticate the
manifest against an on-chain registry, or independently establish that the
EZKL verifier correctly decoded/verified the proof. The permit signer asserts
that the existing worker verified the real proof and that application checks
were correctly performed. A compromised or dishonest active verifier can
attest false evidence/check roots and issue a permit for an otherwise valid
user-authorized batch. Contract-enforced user signatures, amount/limit checks,
allowances, exact transfers, reentrancy protection and replay state still
apply, but they do not repair a false proof claim. The existing circuit's
`check_mode=UNSAFE` semantics also remain unresolved, so this is only a course
prototype. See Phase 2A feasibility report before making proof-security claims.

## Audit events and supported assets

- `BatchSettled` records batch ID/hash, pair ID, clearing price, total base and
  quote amounts, fills hash and participant count.
- `FillSettled` records batch ID/index/leaf digest, buy/sell intent IDs,
  participant wallet addresses and exact base/quote amounts.
- `VerifierSignerUpdated`, `IntentNonceCancelled` and
  `AllocationNonceCancelled` expose verifier and cancellation lifecycle.

Events expose filled participants and amounts needed for settlement history,
but not original order quantities, limits or policy values. Transaction input
still contains the settlement proof/check metadata and all submitted intents
and signatures, so calldata is publicly inspectable. This is not private
on-chain settlement. Standard exact-transfer ERC-20 behavior is required.
Fee-on-transfer, rebasing, callback-dependent accounting and malicious tokens
are unsupported; exact balance-delta checks reject fee/rebase behavior during
settlement. The adversarial reentrant/reverting tokens exist only as local test
contracts, not demonstration assets.

## Interfaces implemented

```text
constructor(address initialOwner, address baseToken, address quoteToken, address verifierSigner)
pairId() view returns (bytes32)
setVerifierSigner(address newSigner)
cancelIntentNonce(uint256 nonce)
cancelAllocationNonce(uint256 nonce)
hashIntent(IntentV2) view returns (bytes32)
hashFill(FillV2) pure returns (bytes32)
hashBatch(BatchV2) view returns (bytes32)
hashAllocation(UserAllocationApprovalV2) view returns (bytes32)
hashPermit(BatchPermitV2) view returns (bytes32)
settleBatch(BatchV2, IntentV2[], bytes[], ProofEvidenceV2[], IntentCheckV2[], FillV2[], UserAllocationApprovalV2[], bytes[], BatchPermitV2, bytes[]) returns (bytes32 batchHash)
```

The ABI types are normative in the Solidity structs and exact EIP-712 strings
in Phase 2B. `settleBatch` is permissionless; authorization is carried by each
participant's signatures and the service permit. Fixed-array caps limit work
and gas. No adapter to existing V1 execution or CipherMesh production flow was
added.

## Verification record

Local toolchain: Node.js 22 on Windows, npm package `ganache@7.9.2` with
`chainId=31337`, Solidity `0.8.30`, optimizer enabled (200 runs), `viaIR=true`,
`evmVersion=prague`, and OpenZeppelin Contracts `5.4.0`. Ganache's optional
µWS native binary is unavailable on this Node build; it falls back to the JS
implementation, which does not change EVM behavior but can slow tests.

The canonical success case uses 2 buyer fills and emits matching before/after
balances, leftover allowances, zero contract balances, batch/nonce state and
per-fill event amounts. Its observed receipt gas was **520,895**; this is a
local measurement for this exact calldata and
environment only, not a Sepolia deployment result. Adversarial tests cover
bad intent/allocation/service signatures, wrong chain/contract domains, token,
batch ID, fill amount, roots, over-limit price, signed pay cap and minimum
receipt, conservation mismatch, cancellation, duplicate batch, insufficient
allowance/balance, a later `transferFrom` revert, verifier epoch rotation and
reentrant `transferFrom`. V1 regression and frozen digest vector tests run in
the same contract suite.

Run from `contracts/`:

```powershell
npm test
```

This compiles every Solidity source and runs the V1 tests, V2 settlement tests,
and the Solidity/Ethers fixed digest harness. The separate repository Python
and TypeScript Phase 2B vector tests should also be included in branch CI; no
Sepolia deployment or real wallet-funded chain transaction is claimed here.

## Known limitations before Phase 3

1. No Sepolia deployment, wallet UI, API persistence/recovery, or end-to-end
   MetaMask demonstration exists yet.
2. Users sign both the intent and its final allocation. Cancellation consumes
   a nonce, but this minimal contract has no bulk nonce invalidation or
   cancellation of a batch already submitted to the mempool.
3. Intent orders are one-shot per nonce even after partial execution; the
   remainder requires a newly signed intent. This avoids cumulative fill
   accounting but adds a user confirmation step.
4. Permit signer, evidence decoding and worker behavior remain trusted; no
   verifier registry, proof calldata or on-chain EZKL verifier is implemented.
5. No formal verification or independent security audit has been performed.
