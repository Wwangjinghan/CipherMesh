# Phase 3A — Flask proof-gated batch preparation

Status: isolated course-testnet prototype. This phase adds a small Flask API beside the existing FastAPI applications; it does not change V1, expose a browser endpoint in the existing gateway, submit transactions, or hold funds.

## Stack and responsibility boundary

The repository's active APIs are Python/FastAPI (`src/layer2_cow/application.py` and `src/testnet/api.py`), while the frozen integer matcher and EZKL worker/provider are Python. This branch uses a separate Flask module (`src/sc6113_api`) so the SC6113 path is directly callable and testable without changing those existing routes. Flask handles JSON/HTTP only. Each proof is verified through the existing `EZKLProofProvider` and its isolated `EzklWorkerClient` subprocess protocol; EZKL is not imported into or run by the long-lived Flask request process. The same Python integer matcher from `src/sc6113_batch/matcher.py` determines fills.

```mermaid
sequenceDiagram
  participant B as Browser / wallet
  participant F as Flask SC6113 API
  participant W as EZKL worker subprocess
  participant M as Integer matcher
  participant C as V2 contract (read only)
  B->>F: signed IntentV2 rows + proof bytes + idempotency key
  F->>C: read chain, pair, verifier epoch/signer and used nonces
  loop each proof
    F->>W: verify against server-pinned manifest
    W-->>F: verification result + worker environment digest
  end
  F->>F: decode public instances; recover/check wallet signatures and policy
  F->>M: validated integer intents
  M-->>F: deterministic fills / clearing price
  F->>C: reread epoch, signer and nonce state before permit
  F->>F: recompute roots + batch hash; sign short-lived BatchPermitV2
  F-->>B: batch/fills, unsigned allocations, permit and service signature
  B->>B: each wallet signs its exact allocation in a later phase
```

The API call is off chain. It does not call `settleBatch`, spend an allowance, or produce a user allocation signature. Settlement remains a separate wallet transaction in the later UI phase.

## Trust and evidence claims

The accepted artifact is selected only by server configuration and validated with `load_and_validate_manifest`; the request cannot select a verifier, artifact, chain, contract, token pair, policy hash, or signer. The worker checks proof bytes against the manifest's compiled circuit, settings, VK and SRS. The API decodes the manifest-specific public instances and commits their canonical integer encoding. For the current artifact, this establishes the configured Bollinger signal computation over its public price window only.

The API separately recovers the wallet's EIP-712 IntentV2 signature, checks the fixed domain, configured pair/tokens, derived intent ID, amount/price bounds through the integer matcher, nonce state, deadline, and the configured signal-to-side policy. It then binds the exact intent digest and proof evidence leaf in IntentCheckV2. **Those application checks are not EZKL constraints.** Reusing a valid proof with a different valid intent is rejected by the service's persistent proof-to-intent binding; that rule is also application state, not a cryptographic intent binding in the circuit.

After all worker checks pass, the service reads a chain timestamp for the evidence verification record. That time is after verification and cannot be ahead of the settlement chain clock. Before signing, it builds the evidence/check roots and final BatchV2 hash itself. BatchPermitV2 signs that batch hash, both roots, the server's service-policy bundle `policyHash`, current `verifierEpoch`, permit nonce, issue time, and deadline under the V2 EIP-712 domain. The contract verifies the configured service signature, current epoch, roots, deadline and replay state. It does **not** validate the service policy's meaning or run EZKL. Compromise of the permit signer or service can falsely attest that proofs and application checks passed. User allocation signatures and ERC-20 allowance remain independent contract-enforced limits; this is not production proof security.

The current artifact declares `check_mode=UNSAFE`. Starting this prototype requires explicit `SC6113_ALLOW_UNSAFE_EZKL=1`; the flag is a visible opt-in for course testing, not a safety upgrade or production approval. Fixture and Mock providers do not occur on the production API construction path. Fakes in unit tests cover only rejection/store behavior; the successful integration test generates and verifies real EZKL proofs.

## API

Run from the repository root with configured environment variables:

```powershell
$env:SC6113_RPC_URL = "http://127.0.0.1:8545"
$env:SC6113_CHAIN_ID = "31337"
$env:SC6113_V2_CONTRACT = "<deployed local V2 address>"
$env:SC6113_BASE_TOKEN = "<test token address>"
$env:SC6113_QUOTE_TOKEN = "<test token address>"
$env:SC6113_PERMIT_PRIVATE_KEY = "<local test verifier key>"
$env:SC6113_POLICY_HASH = "0x<64 hex chars>"
$env:SC6113_INTENT_POLICY_HASH = "0x<64 hex chars>"
$env:SC6113_POLICY_VERSION_HASH = "0x<64 hex chars>"
$env:SC6113_ALLOW_UNSAFE_EZKL = "1"
python -m src.sc6113_api
```

The permit key must be provided only via a protected local environment or secret manager. Never paste it into request bodies, source, logs, screenshots, or committed environment files. Artifact defaults to the ignored local `.runtime/zk-artifacts/ezkl-bb-v1/bollinger-band-v1/manifest.json`; optional `EZKL_ARTIFACT_ROOT`, `EZKL_ARTIFACT_MANIFEST`, `EZKL_WORKER_PYTHON`, `EZKL_WORKER_TIMEOUT_SECONDS`, and `SC6113_IDEMPOTENCY_DB` control local installation/runtime paths.

`POST /api/sc6113/batches/prepare` accepts exactly:

```json
{
  "idempotencyKey": "client-generated-stable-key",
  "intents": [
    {
      "intent": {
        "intentId": "0x…", "owner": "0x…", "pairId": "0x…",
        "baseToken": "0x…", "quoteToken": "0x…", "side": 0,
        "quantityBaseAtoms": 600000000,
        "limitPriceQuoteAtomsPerBaseAtom": 660,
        "maxPayAtoms": 400000000000, "minReceiveAtoms": 450000000,
        "nonce": 401, "deadline": 2000001800, "policyHash": "0x…"
      },
      "signature": "0x…",
      "proofHex": "<real EZKL proof JSON bytes as hex>"
    }
  ]
}
```

There must be 3–8 rows, at least two BUY and one SELL, and at most one intent per owner. Every integer is a JSON integer in the frozen token's smallest unit; no decimal token amounts are accepted. `proofHex` is bounded in size. The API rejects extra top-level keys, so callers cannot inject fills, roots, manifest/policy configuration, batch hash, or chain/contract values.

Success returns `status=AWAITING_USER_ALLOCATION_SIGNATURES`, configured chain/contract, manifest digest, BatchV2 and `batchHash`, deterministic fills, ProofEvidence rows, IntentCheck rows, their roots, per-owner allocation messages without signatures, BatchPermitV2, its digest, service signature, signer/epoch and an explicit statement of the proof claim. Proof bytes and private keys are not echoed. A later phase must have each wallet sign its allocation before contract settlement.

Errors have `{errorCode, stage, retryable}` and never include exception text, proof contents, or key material. Important rejection codes include `EZKL_ARTIFACT_MISMATCH`, `UNSAFE_EZKL_DISABLED`, `EZKL_VERIFY_FAILED`, `EZKL_WORKER_TIMEOUT`, `EZKL_WORKER_CRASH`, `PUBLIC_INSTANCE_DECODE_FAILED`, `SIGNAL_SIDE_MISMATCH`, `INTENT_SIGNATURE_INVALID`, `TOKEN_NOT_ALLOWED`, `INTENT_NONCE_ALREADY_USED`, `NO_CROSS`, `PROOF_INTENT_REBINDING`, `INTENT_NONCE_PENDING`, `VERIFIER_EPOCH_CHANGED`, and `IDEMPOTENCY_KEY_REUSED`. Unexpected failures return only `INTERNAL_ERROR`.

## Retry, storage, and audit

SQLite records an idempotency-key/request digest, exact successful response, proof-to-intent associations and temporary `(owner, intent nonce)` proposal reservations. Replaying the same successful key and canonical request returns the identical response and `Idempotency-Replayed: true`. Reusing a key for different bytes is `409 IDEMPOTENCY_KEY_REUSED`. An in-progress lease returns a retryable conflict; failed processing releases that lease so the same request can retry. Proof bytes themselves are not persisted by this API. A proof digest cannot later be attached to another intent digest. Competing proposals with the same intent nonce are rejected while the permit is live; the V2 contract's used nonce remains the authoritative post-settlement guard. The SQLite store is local course-prototype persistence and requires a durable, backed-up location for a multi-process deployment; this phase does not claim distributed locking or production database availability.

Structured audit logs contain accepted/rejected intent IDs, batch ID/hash and evidence/check roots where available, phase and stable error code. They omit proof bodies, full signed transaction data, private keys and exception text. The response exposes public digests/proof evidence; operators with the request transport can also observe the submitted intent and proof bytes.

## Reproduction and tests

If the ignored local artifact bundle is missing, restore it using the existing real path (one-time setup can be expensive):

```powershell
python -m src.cli --profile demo-real-zk zk-demo
```

Do not add `.runtime/` proving keys or generated artifacts to Git. Run the real three-user Flask-to-worker-to-local-V2 integration (it generates three proofs with the configured proving artifact and validates them through the worker subprocess):

```powershell
$env:SC6113_ALLOW_UNSAFE_EZKL = "1"
python -m pytest -q tests/integration/test_sc6113_service_real.py -p no:cacheprovider -s
```

The integration checks a three-intent/two-fill batch and service signature against the deployed V2 `hashPermit`, exact idempotent replay, changed proof body, wrong wallet signature, signal/side mismatch, and rebinding a previously verified proof to another valid intent. It uses ephemeral test wallets and keys created in memory. Unit/API and frozen protocol regressions:

```powershell
python -m pytest -q tests/test_sc6113_api.py tests/test_sc6113_eip712_vectors.py tests/test_sc6113_batch_matcher.py -p no:cacheprovider
python -m pytest -q -m ezkl tests/integration/test_ezkl_real.py -p no:cacheprovider
cd contracts; npm test
```

The success test is real EZKL proof generation and verification, but the current circuit uses `UNSAFE` checking mode and this local service-signature gate is not production-safe. It is still precisely distinct from the contract directly verifying a ZK proof.

## Next phases

- **Phase 3B:** persist proposal lifecycle beyond the local idempotency store, expose status/retry/cancel/query APIs, reconcile signed allocation submissions, and index V2 settlement/revocation events for history.
- **Phase 4:** browser intent submission, batch/fill display, per-user allocation review, MetaMask signing/allowance/settlement controls, and transaction status/history UI.
- **Phase 5:** broaden adversarial API and end-to-end tests, testnet deployment and verification, screenshots/video/report evidence, and document the remaining service trust/UNSAFE limitations.
