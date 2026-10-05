# Phase 3B — Flask proposal lifecycle and V2 history

Status: implemented local course prototype. This phase extends the separate Flask module in `src/sc6113_api`; V1 APIs and settlement behavior are unchanged. It does not provide a browser, Sepolia deployment, or a direct EZKL verifier in Solidity.

## Flow and trust boundaries

```mermaid
sequenceDiagram
  participant U as Three user wallets
  participant F as Flask + SQLite
  participant W as EZKL worker subprocess
  participant M as integer matcher
  participant O as configured local operator
  participant C as V2 contract
  U->>F: signed IntentV2 + real proof
  F->>W: verify against pinned manifest
  W-->>F: verified public instances / signal
  F->>F: wallet and policy checks
  F->>M: valid integer intents
  M-->>F: frozen fills and allocations
  F->>F: persist roots, batch, permit (one DB transaction)
  F-->>U: per-owner allocation EIP-712 data
  U->>F: each owner signs their saved allocation
  F->>F: atomically mark READY only after all signatures
  O->>F: request controlled relay (or fetch calldata for own wallet)
  F->>C: settleBatch once; receipt is authoritative
  C-->>F: BatchSettled + FillSettled logs
  F->>F: receipt reconciliation, confirmation depth, indexed history
```

The proof path and its limitations remain as described in [Phase 3A](PHASE3A_BACKEND.md): EZKL verifies its Bollinger computation only; the service separately checks signed intent semantics and signs BatchPermitV2. `UNSAFE` artifacts require explicit `SC6113_ALLOW_UNSAFE_EZKL=1`, so this is a course testnet prototype. Solidity validates signatures, roots, nonce/expiry and DvP invariants; it does not verify EZKL.

`settleBatch` is permissionless in V2; there is no submitter role. Users keep tokens in their wallets and authorize ERC-20 allowance. This service supports either its `calldata` response for a user/operator wallet transaction or an explicitly enabled local operator relay. The relay key is a separate setting from the verifier key and startup rejects using the same address. An API acceptance or broadcast is never treated as a settlement: the receipt, `BatchSettled` event and V2 `batchStatus` must agree. Failed transaction receipts become `FAILED_ONCHAIN`; EVM revert atomicity means token transfers and nonce/batch state roll back.

## Persistence, states, and recovery

`SC6113_IDEMPOTENCY_DB` points to one SQLite file. Startup runs idempotent `CREATE TABLE IF NOT EXISTS` initialization and adds `sc6113_batches.idempotency_key` where absent; `PRAGMA user_version=1`. Main objects are:

| Table | Data |
|---|---|
| `sc6113_requests` | idempotency key, canonical request digest, processing lease and cached response |
| `sc6113_attempts` | `PROOF_PENDING`, `MATCH_PENDING`, `REJECTED` or accepted state, error code and time |
| `sc6113_proof_bindings` / `sc6113_intent_reservations` | digest-to-intent anti-rebinding and temporary owner/nonce reservation |
| `sc6113_batches` | chain + contract + batch identity/hash, deadline, lifecycle state, frozen signed payload, operator tx and receipt metadata |
| `sc6113_allocations` | per-owner frozen allocation, intent/allocation nonce, wallet signature and decline bit |
| `sc6113_lifecycle_events` | append-only service transitions and their source/error summary |
| `sc6113_index_events`, `sc6113_index_blocks`, `sc6113_index_cursor` | idempotent `(chainId, contract, txHash, logIndex)` logs, canonical block hashes and rescan cursor |

The externally visible proposal states are `AWAITING_USER_SIGNATURES`, `READY_TO_SUBMIT`, `SUBMITTED`, `MINED`, `CONFIRMED`, `FAILED_ONCHAIN`, `EXPIRED`, and `CANCELLED`. Earlier proof/match attempts are queryable separately. Only server-created frozen fills/roots are stored. The last allocation signature transaction uses `BEGIN IMMEDIATE` and sets `READY_TO_SUBMIT` only if no participant is unsigned or declined; repeating the identical signature is idempotent, another signature after it is recorded is rejected. Expired or canceled proposals are not edited into new proposals: users must prepare and sign a new batch/permit.

After restart, the same DB restores unsigned allocations, signatures and signed transaction bytes. Retrying submit re-broadcasts the exact same signed operator transaction and nonce; receipt lookup is authoritative. Index sync starts at configured `SC6113_INDEXER_START_BLOCK`, scans through `latest - confirmations + 1`, and rechecks a configurable recent block window. If a saved block hash changes, affected events become noncanonical and scanning rewinds. Repeated scans use the unique chain/contract/transaction/log key. Default confirmation depth is one for the local EVM; raise it for a public testnet.

V2 exposes user nonce cancellation as `cancelIntentNonce(uint256)` and `cancelAllocationNonce(uint256)`, with `IntentNonceCancelled(owner,nonce)` and `AllocationNonceCancelled(owner,nonce)`. A signed API decline is an **offchain batch cancellation only**; it is not a chain nonce cancellation. Conversely, a chain nonce-cancel event is indexed and cancels matching unsigned/ready local proposals. Current contract nonce usage is also checked immediately before submission. The chain remains authoritative; a service-side status never claims a nonce was invalidated unless it observed V2 state/event.

## HTTP interface

All service-owned data is labelled separately from indexed chain facts. Batch status contains IDs, hash, signature counts, transaction/receipt fields and indexed events; it omits the complete intent set and proof details. Owner allocation lookup returns only that owner's frozen allocation and typed signing package. History is derived from confirmed V2 logs and includes block/transaction/log coordinates.

| Method + path | Purpose |
|---|---|
| `POST /api/sc6113/batches/prepare` | Phase 3A real proof/app-check/match preparation; persists proposal and returns unsigned allocations/permit |
| `GET /api/sc6113/requests/{idempotencyKey}` | Service-side prepare attempt (`PROOF_PENDING`, `MATCH_PENDING`, `REJECTED`, etc.) |
| `GET /api/sc6113/batches/{batchId}` | Current lifecycle status and indexed batch events |
| `GET /api/sc6113/batches/{batchId}/allocations/{owner}` | Owner-specific EIP-712 `UserAllocationApprovalV2` and `BatchDeclineV2` data |
| `POST /api/sc6113/batches/{batchId}/allocations/{owner}/signature` | Body `{ "signature": "0x…" }`; server reconstructs typed data, checks EIP-712 domain and recovered owner |
| `POST /api/sc6113/batches/{batchId}/allocations/{owner}/decline` | Signed offchain decline body `{ "deadline": integer, "signature": "0x…" }` |
| `GET /api/sc6113/batches/{batchId}/calldata` | Frozen `chainId`, `to`, `value=0`, `data`; only ready/previously submitted batches |
| `POST /api/sc6113/batches/{batchId}/transactions/{owner}` | Track a participant wallet's transaction after checking sender, destination, native value and exact server-recomputed calldata |
| `POST /api/sc6113/batches/{batchId}/submit` | Optional explicitly configured operator relay; returns reconciled service/receipt state, never just “settled” on acceptance |
| `POST /api/sc6113/indexer/sync` | Resume idempotent V2 log scan from durable cursor |
| `GET /api/sc6113/history/{owner}` | Confirmed chain fills and nonce cancellation logs, with chain source coordinates |

Errors are stable `{errorCode,stage,retryable}` responses. Notable lifecycle errors are `ALLOCATION_SIGNER_MISMATCH`, `ALLOCATION_ALREADY_SIGNED`, `BATCH_NOT_AWAITING_SIGNATURES`, `BATCH_EXPIRED`, `BATCH_NOT_SUBMITTABLE`, `OPERATOR_SUBMISSION_DISABLED`, `CHAIN_NONCE_UNAVAILABLE`, `TX_REVERTED`, `CHAIN_RECEIPT_MISMATCH`, and `IDEMPOTENCY_RESULT_EXPIRED`.

## Cancellation, failed transactions, and retention

Wallet refusal can be sent as an EIP-712 decline bound to batch hash, wallet, deadline, V2 chain/domain. It marks the whole offchain proposal `CANCELLED`; no money has moved. Missing wallet approvals keep the batch awaiting signatures until expiry. Chain nonce cancellation is independently performed by the wallet directly against V2 and indexed from its events. A failed onchain attempt remains `FAILED_ONCHAIN`; while both batch and permit remain valid, the same immutable signed calldata may be retried. The service does not mutate or re-sign its frozen batch. If it expires, a new batch and fresh signatures/permit are required. Because reverted transactions are atomic, allowances remain unchanged on revert and can be revoked by the wallet. The service never custody-holds user assets.

Raw proof bodies are not stored in this lifecycle DB. The successful idempotency response, signed intent/allocation payloads and service permit are retained to support retries and audit, then removed by `cleanup_expired_payloads` after permit expiry + `SC6113_RAW_RETENTION_SECONDS` (default seven days) for terminal batches. Public batch hashes, status transitions, nonce reservation hashes and chain history remain. After cleanup a successful idempotency key returns `410 IDEMPOTENCY_RESULT_EXPIRED` rather than silently re-running the old proposal. Run cleanup explicitly:

```powershell
python -m src.sc6113_api.cleanup
```

The SQLite file contains private intent details and signatures until cleanup; keep it in ignored `.runtime/` or another protected local directory. Do not log request bodies, proof bytes, signed transaction bytes or private keys. This local prototype has no authentication/rate limit and SQLite is not a horizontally scalable lock manager; do not expose it as a public service.

## Local demonstration and verification

The integration fixture starts a local Ganache EVM, deploys the standard test ERC-20s and V2 settlement contract, generates and verifies three real EZKL proofs, makes three wallets sign their exact allocations, approves tokens, executes one two-fill settlement via a participant wallet, restarts Flask over the same SQLite file, syncs events, and compares wallet balances and history. Run it with the ignored Phase 2A artifact bundle available:

```powershell
$env:SC6113_ALLOW_UNSAFE_EZKL = "1"
python -m pytest -q tests/integration/test_sc6113_service_real.py::test_real_three_user_proofs_prepare_permit_and_exact_idempotent_retry -p no:cacheprovider -s
```

This test is deliberately local-only. It creates ephemeral test keys in memory and does not submit to Sepolia. V2 contract regression remains `cd contracts; npm test`.
