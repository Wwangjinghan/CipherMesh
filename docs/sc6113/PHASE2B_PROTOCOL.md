# SC6113 Phase 2B - V2 Batch Protocol Freeze

Status: protocol freeze and isolated core only. This is a Sepolia test-asset
course prototype. It does not modify or call the CipherMesh V1 testnet path,
the existing float matcher, frontend, or a settlement contract. Phase 2A's
EZKL boundary remains authoritative: the current circuit proves its public
price-input/Bollinger-output relation only.

## 1. Evidence chain and what each signature says

```mermaid
flowchart LR
  P[Real EZKL proof + manifest + public instances] -->|ProofEvidence digest| E[Verified signal evidence]
  E --> C[IntentCheck: recover wallet signature + policy checks]
  I[Signed IntentV2] --> C
  C -->|evidence/check roots| B[Canonical fills + BatchV2 hash]
  B --> U[Each user signs own exact allocation]
  B --> S[Verifier service signs short-lived BatchPermit]
  U --> X[Phase 2C contract checks user signatures]
  S --> X
  X --> T[Atomic token settlement; contract does not verify EZKL]
```

The four gates are separate objects, not aliases:

| Object | Minimum content and digest rule | Assertion / signer |
|---|---|---|
| `IntentV2` | `intentId`, `owner`, `pairId`, `baseToken`, `quoteToken`, `side` (`0=BUY`, `1=SELL`), `quantityBaseAtoms`, `limitPriceQuoteAtomsPerBaseAtom`, `maxPayAtoms`, `minReceiveAtoms`, `nonce`, `deadline`, `policyHash`; EIP-712 `IntentV2` struct hash | User's wallet authorizes exactly these order terms. For BUY, pay token is quote and receive token base; for SELL, pay base and receive quote. `maxPayAtoms`/`minReceiveAtoms` are in the respective token's smallest unit. Unused direction terms are not inferred from display strings. Proof/check digests are deliberately not in this initial user signature because they are produced after intent submission. |
| `ProofEvidence` | `proofDigest=keccak256(proof bytes)`, validated `manifestDigest`, circuit/model version hashes, canonical public-instance digest, decoded signal enum, verifier build/version, actual verification record digest and verification time; `ProofEvidenceV2` ABI type-hash leaf | Evidence store retains proof bytes/reference plus these fields. It records a real worker result; a boolean field alone is not evidence. The circuit proves only the configured Bollinger relation. |
| `IntentCheck` | `intentDigest`, `proofEvidenceDigest`, recovered wallet, decoded signal, intent side/quantity/limit, nonce/deadline, user `policyHash`, service `policyVersionHash` and outcome code; `IntentCheckV2` ABI type-hash leaf | Service recomputes the wallet signature and independently checks expiry/nonce/pair/amount bounds and policy mapping (signal 1 requires BUY, signal 2 requires SELL, signal 0 means no fill). These are application checks, not EZKL constraints. A signal-policy version change changes the digest. |
| `FillV2` | `batchId`, sequential `fillIndex`, `buyIntentId`, `sellIntentId`, `quantityBaseAtoms`, `priceQuoteAtomsPerBaseAtom`, exact `quoteAmountAtoms`; leaf is `keccak256(abi.encode(FILL_TYPEHASH,...))`; list is sorted by `fillIndex`, root is `keccak256(abi.encode(bytes32[] leafHashes))` | Matcher output only. Per-fill identities and amounts are committed by the batch root. |
| `BatchV2` | `batchId`, `pairId`, token addresses, clearing price, base total, `fillsHash`, `intentRoot`, `proofEvidenceRoot`, `intentCheckRoot`, deadline, matcher-version hash; EIP-712 `BatchV2` struct hash | Commits the final match, the user's signed order terms and both service-generated evidence collections. Intent/evidence/check roots use sorted `intentId` order and leaves below; no JSON serialization is signed. |
| `UserAllocationApprovalV2` | `batchHash`, owner, that owner's sorted-fill allocation digest, side, base/quote debits and credits, generic `maxPayAtoms`/`minReceiveAtoms`, wallet allocation nonce and deadline; EIP-712 struct hash | Each participant separately authorizes the actual batch-specific transfer amounts and a lower/upper bound in that side's pay/receive token. One active intent per wallet per pair per batch keeps side and bounds unambiguous in this course version. |
| `BatchPermitV2` | `batchHash`, evidence root, check root, configured service policy-bundle `policyHash`, `verifierEpoch`, service permit nonce, issue time and short deadline; EIP-712 struct hash | Current verifier service key says it completed the off-chain real-proof verification and application checks for this exact batch under this service policy bundle. The contract verifies the service signature and current epoch, **not** EZKL. The permit policy hash is the server policy bundle identity; per-intent user policy hashes remain in IntentV2/IntentCheckV2 and the check root. |
| `Settlement` / `ExecutionReceipt` | Settlement intent is `batchHash`; on-chain receipt records chain, contract, tx/block/log, batch hash, event fill root and reconciliation status | A transaction receipt becomes success only after event and expected token deltas reconcile. The old `ExecutionReceiptRow` remains Mock Router evidence, not an EVM receipt. |

### Canonical IDs, domain and signatures

- `pairId = keccak256(abi.encode(keccak256("SC6113_PAIR_V2"), chainId, baseToken, quoteToken))`.
- `intentId = keccak256(abi.encode(keccak256("IntentIdV2(address owner,bytes32 pairId,uint256 nonce)"), owner, pairId, nonce))`. The EIP-712 domain scopes the signed intent to chain and settlement contract. An owner cannot reuse a nonce for a different intent; Phase 2C must record owner-scoped used nonces and support explicit cancellation/invalidation.
- `intentRoot = keccak256(abi.encode(bytes32[] intentDigests))`, where each digest is the user's EIP-712 `IntentV2` digest and entries are sorted by raw `intentId` bytes. The contract must rebuild this root from the exact signed IntentV2 rows passed to settlement and recover each wallet signature.
- `batchId` is a fresh bytes32 identifier for each immutable match attempt. A changed intent set, evidence root, fill, deadline or matcher version requires a new ID, hash and signatures. `batchHash` is EIP-712 digest, not the ID.
- Domain for every V2 signed structure: name `CipherMeshSC6113`, version `2`, `chainId`, `verifyingContract`. It is distinct from V1 (`CipherMeshTestnetSettlement`, version `1`), so V1 and V2 signatures are not interchangeable. Chain and contract are domain fields, not redundant struct fields.
- `UserAllocationApprovalV2` and `BatchPermitV2` include the same final `batchHash`. The batch contains evidence/check/fill roots. A changed chain/contract changes every EIP-712 digest; changed roots or fills change the batch hash; that in turn invalidates user and service signatures.
- Service stores all proof/evidence/check records and signs roots only after deterministic re-computation. `ProofEvidence` and `IntentCheck` leaves are ABI encoded with their declared type hashes, never JSON hashes. A user signature does not assert EZKL correctness; a service permit is a trusted service attestation.
- **Phase 2C protocol amendment:** `BatchPermitV2.verifierEpoch` starts at 1 and is incremented whenever the owner rotates or revokes the verifier signer. The contract accepts only the current epoch, so an unexpired permit signed under a prior service configuration cannot become valid again if that key is later restored. This is included in the EIP-712 struct and test vector below.
- **Phase 2C protocol amendment:** `IntentCheckV2` also includes the user's signed `policyHash`, in addition to the verifier's `policyVersionHash`. This lets the contract verify that the service's application-check leaf refers to the exact policy identifier committed by the wallet's IntentV2. It still does not prove that the policy computation was honest; that claim remains covered only by the service permit trust boundary.
- **Phase 3A protocol amendment:** `BatchPermitV2.policyHash` commits to the service-configured policy bundle used for all application checks in the batch. It is distinct from per-intent `policyHash` and `IntentCheckV2.policyHash`; the signed `intentCheckRoot` commits to each per-intent value. The contract checks the service signature over this bundle identifier but does not execute the policy. This field was added before implementing the permit signer and the cross-language vector/signature were regenerated.

Exact EIP-712 type strings (field order is normative):

```text
IntentV2(bytes32 intentId,address owner,bytes32 pairId,address baseToken,address quoteToken,uint8 side,uint256 quantityBaseAtoms,uint256 limitPriceQuoteAtomsPerBaseAtom,uint256 maxPayAtoms,uint256 minReceiveAtoms,uint256 nonce,uint256 deadline,bytes32 policyHash)
FillV2(bytes32 batchId,uint256 fillIndex,bytes32 buyIntentId,bytes32 sellIntentId,uint256 quantityBaseAtoms,uint256 priceQuoteAtomsPerBaseAtom,uint256 quoteAmountAtoms)
BatchV2(bytes32 batchId,bytes32 pairId,address baseToken,address quoteToken,uint256 clearingPriceQuoteAtomsPerBaseAtom,uint256 totalBaseAtoms,bytes32 fillsHash,bytes32 intentRoot,bytes32 proofEvidenceRoot,bytes32 intentCheckRoot,uint256 deadline,bytes32 matcherVersion)
UserAllocationApprovalV2(bytes32 batchHash,address owner,bytes32 allocationDigest,uint8 side,uint256 baseDebitAtoms,uint256 baseCreditAtoms,uint256 quoteDebitAtoms,uint256 quoteCreditAtoms,uint256 maxPayAtoms,uint256 minReceiveAtoms,uint256 nonce,uint256 deadline)
BatchPermitV2(bytes32 batchHash,bytes32 proofEvidenceRoot,bytes32 intentCheckRoot,bytes32 policyHash,uint256 verifierEpoch,uint256 permitNonce,uint256 issuedAt,uint256 deadline)
```

Exact non-EIP-712 leaf schemas are fixed as follows. Their leaf digest is
`keccak256(abi.encode(keccak256(UTF8(typeString)), fields...))`; each root is
`keccak256(abi.encode(bytes32[] leafDigests))` with leaves sorted by raw
`intentId` bytes (one evidence and one check per accepted intent in this
version):

```text
ProofEvidenceV2(bytes32 intentId,bytes32 proofDigest,bytes32 manifestDigest,bytes32 circuitVersionHash,bytes32 modelVersionHash,bytes32 publicInstancesDigest,uint8 signal,bytes32 verifierBuildHash,bytes32 verificationRecordDigest,uint64 verifiedAt,uint64 expiresAt)
IntentCheckV2(bytes32 intentId,bytes32 intentDigest,bytes32 proofEvidenceDigest,address recoveredSigner,uint8 signal,uint8 side,uint256 quantityBaseAtoms,uint256 limitPriceQuoteAtomsPerBaseAtom,uint256 nonce,uint64 intentDeadline,bytes32 policyHash,bytes32 policyVersionHash,uint8 outcome)
```

`signal` uses the current circuit codes `0=HOLD, 1=BUY, 2=SELL`; `outcome`
uses `1=ACCEPT`, with any non-accept outcome excluded from a permit. `proof`
bytes are retained by content digest/reference and are not put in the EVM
calldata. A fill root commits to every row; a user's `allocationDigest` is the
same ABI-encoded `bytes32[]` root over that owner's fill leaves sorted by
`fillIndex`.

## 2. Integer units and deterministic matching

Only tBTC/tUSDC is in scope: tBTC has 8 decimals (1 BTC = 100,000,000
base atoms), tUSDC has 6 decimals (1 USDC = 1,000,000 quote atoms). All
quantities, prices, caps, fills and transfer amounts are nonnegative integers;
no float/Decimal value enters an order digest or token transfer.

Price is `quote-token atoms per base-token atom`. Thus 64,500 USDC/BTC is
`64,500 * 10^6 / 10^8 = 645` quote atoms per BTC satoshi. Fill quote amount is
exactly `quantityBaseAtoms * clearingPrice`; multiplication overflow is
rejected. This representation has no rounding. Prices not representable at
this tick are rejected at input; more general rational prices and rounding
policies are future work.

Matcher `SC6113_INTEGER_UNIFORM_V1`:

1. Validate one pair, unique intent IDs, at most one active intent per owner in this batch, owner nonce uniqueness, positive uint256 values and `deadline > now`.
2. Candidate prices are sorted unique intent limits. At each `p`, demand is BUY quantity with limit `>= p`; supply is SELL quantity with limit `<= p`; volume is `min(demand,supply)`.
3. Select maximum volume. If multiple candidate prices tie, choose integer midpoint of the lowest/highest winning price, rounded down: `(low+high)//2`. No positive volume means `NO_CROSS`, empty fills, no permit.
4. Each side is pro-rata allocated among orders eligible at clearing price. Compute floor shares, then give remaining atoms by descending exact remainder; ties use ascending lowercase fixed-width `intentId` bytes. This ensures exact side totals.
5. Pair allocated BUY and SELL queues in ascending `intentId` order; write sequential fills. Each fill amount is exact multiplication at the same price. Input order cannot affect output order. Reject the whole proposed batch if any filled intent exceeds its side-specific `maxPayAtoms` or fails `minReceiveAtoms`; do not silently lower the minimum or drop one allocation after hashing.

**Three-intent vector:** Alice BUY 600,000,000 atoms (6 BTC) limit 660;
Ben BUY 400,000,000 (4 BTC) limit 650; Carol SELL 800,000,000 (8 BTC)
limit 640. The maximizing interval is [640,650], clearing 645 (=64,500
USDC/BTC). Alice receives 480,000,000 atoms (4.8 BTC), pays 309,600,000,000
quote atoms; residual 120,000,000. Ben receives 320,000,000 (3.2 BTC), pays
206,400,000,000 quote atoms; residual 80,000,000. Carol sells 800,000,000 and
receives 516,000,000,000 quote atoms (516,000 USDC). Thus Alice and Ben each
have an original order strictly greater than fill size; both are genuinely
partially filled. Base quantity and quote amount conserve exactly.

## 3. Cross-language fixed vector

`test-vectors-v2.json` is the canonical synthetic vector. It contains exact
EIP-712 values, fill leaves/root, digests and signatures; signing keys are not
stored. The fixed EIP-712 domain is chain `31337`, contract
`0x1000000000000000000000000000000000000001` (test vector only). Its expected
digests are:

| Primary type | Digest |
|---|---|
| `IntentV2` (Alice) | `0xe00aa03c737616120546170ac05b095944310a064161dc5dda6af6706be7df2f` |
| `BatchV2` | `0x226857f2368623411e448cfbdf22412bb290e99b010082e4c784ec19effb2fc8` |
| `UserAllocationApprovalV2` (Alice) | `0x8fa8d713a54fb7c5d8d42064fe525cbe57dbe6409bc7b10f8338f6ed2b3b069b` |
| `BatchPermitV2` | `0x2e3d3bdf3ce4b2824c62059f4fb1fb96ce1515bf0808b9824e8eaed909f82b77` |

The successful synthetic three-wallet vector commits `intentRoot=0x81e1cf6c8fd67571d1e89149e1e398fc1377d45eabd1cc85ea42ce53c64e88e1`, fill root `0xfb8a17ac3b2b5cca634a5e789fdae089d7b8e8880ed4d651474dffd64b819d8a`, evidence root `0x5e7cdf90cd52a54e9f1040ab13d52c14bd40806963ebc0adf64d884ee131ae9a`, and check root `0xb4d1fbd3ecc12f001898d27d6899da653bd16ae4bee95ee6b0bc92719aa67001`. Its proof records are explicitly synthetic digest fixtures and must never be shown as real EZKL evidence.

Python `eth-account` and TypeScript `ethers` independently encode/recover the
vectors. `SC6113DigestHarness.sol` is deliberately digest-only: local Ganache
checks its four Solidity EIP-712 digests and fill leaf/list-root encoding
against ethers. It has no token calls, signatures authorization, mutable
state, or settlement function; it is not a V2 settlement contract.

The mutation suite changes chain ID, verifying contract, token, total/fill
amount, min receive, batch ID, proof root, check root, deadline and allocation
nonce. Each changes the corresponding digest. This establishes only hash
separation. **It does not establish future contract rejection.** Expiry,
used-nonce rejection, token balances/allowances, signature recovery, fill
conservation, and duplicate-batch rejection must be tested in Phase 2C. Two
different objects with the same user nonce can have different digests; only
the contract's owner-scoped nonce state prevents replay.

`test-vectors-v2.json` also records an exact digest for each mutation. The
same-owner/same-nonce/different-batch vector still has a well-formed, different
digest: the digest itself does not make that nonce single-use. Only persistent
contract nonce state can reject it after the first accepted use.

Representative expected tamper digests from that file:

| Mutation | Expected digest |
|---|---|
| Different chain ID | `0xf191c348e6dc302d06ae89ac86443060014b6333892e96bbaf74e333a240a112` |
| Different verifying contract | `0x61819ee53acd299c97b0ac56d25257726b5c7ad0a24d5006e072880b38c8f538` |
| Different base token | `0x116c487df93878be1c1e2ad475c6769a7c0d2266fe70c3de592e2c8984490b75` |
| Changed total base | `0x743f51e8f9e7cae3f8c712c294f6c10e4d7ce3fa8b1bd8acc9ce36c6d6ed11a0` |
| Changed minimum receive | `0x52792c16113c2c7583d447a1e2a5debb416fe1a139817676a44270218b4ae3ff` |
| Changed batch ID | `0x151a53d206996cb66aea3417a80ee8748b1dd2801701387a9c63d079879f3a04` |
| Changed proof root | `0x8ed61c92c0a55d07e95891b274d56cb2e4e97d43f3d6ae66a7f1d9b212a82f6f` |
| Changed check root | `0x00f875057acd57e0577fbdf10549758ac95dd28a738dd583e8dcbc356334ce59` |
| Changed deadline | `0x4f277469f76ec7efeef7c8a0e38a0d9ef6776282ed9f2c84df8aaf6e6f186c2c` |
| Changed allocation nonce | `0x25fda1adc27a96eb8c2d746b908844724d2d1d81adaec6113c2ec0ec2b31a333` |
| Same owner/nonce, different batch | `0x99d24b09c39727c1d4d865b8c804ca110b2c82ab719442cdc5894d9bc47fd553` |
| Changed fill quantity | `0x17be52cd59f2e385fa5a9f8a3c50b50c091fa1c6c0519407f35c04004c7fa245` |

## 4. Evidence boundary and trust / privacy limits

Phase 2A's real path (`src/privacy/ezkl_manager.py`, `src/privacy/ezkl_worker.py`,
`src/privacy/proof_provider.py`, and `experiments/ezkl/sc6113_binding_probe.py`)
verifies the configured public-input Bollinger proof. Its public instances are
20 prices plus five outputs. The current proof does not constrain intent ID,
side, quantity, limit, commitment, or match. The service must parse output
instances under the manifest schema, validate a real proof and then run
`IntentCheck` against the signed intent. A proof's signal is a market signal,
not evidence of order authorization.

The local artifact's `settings.json` has `run_args.check_mode=UNSAFE` and
top-level `check_mode=UNSAFE`; it also records
`ignore_range_check_inputs_outputs=false` and required range-check entries.
The worker pins manifest hashes and calls EZKL prove/verify; the installed
23.0.5 Python stubs describe prove/verify file inputs but do not document the
soundness meaning of this setting. The checked repo and artifact therefore
confirm the configured value but do **not** establish what security checks
UNSAFE omits or a range-soundness claim. Preserve the Phase 2A caveat; unless
the exact release semantics are independently verified, this remains a
course-testnet prototype. See the [EZKL documentation](https://docs.ezkl.xyz/)
and pinned artifact manifest before changing that claim.

Trust: a compromised service verifier/permit key can falsely claim an
evidence/check root was verified and can permit an invalid match. It cannot
change users' exact signed allocations, exceed allowance or forge user
signatures; a future contract must enforce those boundaries. Contract does not
run EZKL. Public price inputs/outputs remain public. Intents and matching are
off-chain before publication, but wallet addresses, approvals, settlement
calldata, token sizes, counterparties, timing and emitted fills become
observable on-chain. This is not a dark pool or private settlement claim.

## 5. Phase 2C contract invariants (implemented; details and tests)

- EIP-712 V2 domain fixed to the deployed chain and `address(this)`; allowlisted service permit signer; recover every participant signer against exact allocation hash.
- Rebuild the sorted `intentRoot` from submitted `IntentV2` typed digests; recover each user's intent signature; check owner-scoped nonce unused, deadline, pair/tokens and policy hash. For every fill, ensure both referenced intents exist, sides are BUY/SELL, limits admit the clearing price, cumulative base fill does not exceed signed quantity, computed quote amounts are exact, and direction-specific pay/receive caps/minima hold.
- Require `block.timestamp <` intent, allocation and permit deadlines; require issued-at bounds; one used intent nonce per owner, one used allocation nonce per owner, one service nonce per permit, and one processed batch hash/ID. Include cancellation/nonce invalidation before matching.
- Check pair/token allowlist, nonzero distinct tokens, one intent per wallet/pair/batch, side/limits, nonzero bounded quantities, bounded arrays and fills, exact `quantity * price == quote`, equality of BUY/SELL base totals and quote debit/credit totals, fill root, evidence/check roots, batch hash and every user's exact allocation aggregates/caps.
- Ensure actual transfer token/amount direction follows side; pull only exact signed debits with `transferFrom`; no arbitrary spender, deposit custody or admin withdrawal. Check minimum received via signatures and either token balance deltas or exact-transfer allowlisted test tokens; fee-on-transfer/rebasing tokens are rejected.
- Set replay state before external token calls, use reentrancy guard, and rely on EVM transaction atomicity: any invalid signature, insufficient balance/allowance, token failure or event-path revert reverts all transfers/state. Reconcile status off-chain from canonical event and chain balances; do not retry unknown pending tx until transaction lookup.
- No settlement call unless every intent participant has authorized an exact allocation (including an empty allocation for a fully unfilled order) and the service permit matches the final hash. Unfilled balances never leave user wallets; users may revoke any remaining ERC-20 allowance. No custodial withdrawal path is needed in this allowance model.

## 6. Validation and remaining risks

Implemented in Phase 2B: pure matcher, typed-data schemas/helpers, fill leaf
root helper, shared test vector, and digest-only Solidity harness. Phase 2C
adds `CipherMeshBatchSettlementV2.sol` and local-EVM settlement tests; see
`PHASE2C_SETTLEMENT.md`. Existing V1 tests remain a regression guard.

Remaining risks:

1. **EZKL UNSAFE semantics and artifact provenance:** verify release-specific range/soundness implications; decide whether to regenerate a safer artifact or keep it explicitly prototype-only.
2. **Production verifier key custody and incident recovery:** the owner can rotate or revoke the signer, but key custody and owner security are operational trust assumptions.
3. **Course testnet readiness:** verify Sepolia deployment/funding for three independent wallets and exact ERC-20 behaviors before claiming a public-chain demo.

V1 stays unchanged. No SC6113 API, UI, settlement or matcher routing into the
main CipherMesh flow is introduced by this isolated core.
