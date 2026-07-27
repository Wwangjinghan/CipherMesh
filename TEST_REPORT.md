# CipherMesh Test Report — Phase 3

Date: 2026-07-27
Platform: Windows, Python 3.13.7, pytest 9.0.3
Scope: Fixture Proof + simulated funds + Mock Router only

## Version baseline

Phase 2 was reproduced before Phase 3 work:

```text
pytest -q -m "not ezkl" -p no:cacheprovider
172 passed, 1 deselected, 1 warning in 10.68s
```

It was committed and tagged successfully:

```text
62fcdd3 feat: decouple proof providers and e2e fixtures
tag: proof-provider-v1
```

The previously ignored 157 MB `zk_artifacts/pk.key` and the remaining ZK
artifacts stayed outside Git. No real environment file, private key, database,
or credential was added. Phase 3 changes are intentionally not committed.

## Actual three-layer data flow

```text
Layer 1 orchestrator
  -> HOLD stops before Witness/proof/order
  -> BUY/SELL produces schema v1 Intent + Fixture ProofReceipt
  -> HTTP /submit_intent
  -> ProofProvider verification
  -> persistent ProcessedIntent replay boundary
  -> BatchAuctionEngine internal matching
  -> BatchSettlement + ExecutionJob in one DB transaction
  -> ExecutionWorker claims due job outside settlement transaction
  -> deterministic OrderShredder plan
  -> persistent ExecutionSlices
  -> StealthDispatcher with Mock Router only
  -> durable router receipt and slice/job audit state
```

Proof verification occurs before the Intent enters matching, settlement, or
execution. Rejected proof requests create no ProcessedIntent, settlement, job,
or Layer-3 call. The old `route_net_exposure_to_layer3()` function is now only
a compatibility notification; the persisted ExecutionJob is the real handoff.

## Persistent schema and uniqueness

Phase 3 adds:

- `processed_intents`: task/trace/order IDs, schema version, canonical payload
  hash, proof digest/provider/nonce, commitment and versions, market data,
  timestamps, verification/status and settlement ID.
- `batch_settlements`: durable BatchAuction result and net exposure.
- `execution_jobs`: outbox state, constraints, router mode, attempts,
  scheduling, error, claim lease, timestamps and optimistic version.
- `execution_slices`: stable sequence, quantity, schedule, address reference,
  plan version, idempotency key, request hash, status and router receipt.
- `execution_attempts`: every slice attempt and retry classification.
- `execution_receipts`: durable Mock Router idempotency result.

Database constraints:

- primary key on `processed_intents.order_id`;
- unique proof digest;
- unique nonce;
- unique `(task_id, order_id)`;
- unique `(settlement_id, symbol, side)` execution exposure;
- unique `(execution_job_id, sequence)`;
- unique slice idempotency key;
- unique execution receipt idempotency key and router receipt ID.

These constraints are the final race boundary. The process lock only avoids
duplicate verification work in one process; it is not treated as the security
boundary.

## Replay and idempotency semantics

- Exact duplicate Intent: returns the existing durable result with
  `idempotent_replay=true`.
- Same ID with different payload: HTTP 409 `INTENT_CONFLICT`.
- Reused proof digest or nonce with different content: conflict.
- Replay remains detectable after DB close/reopen.
- Concurrent identical submission lands once.
- Settlement replay returns its existing ExecutionJob and creates no second job.
- Stable slice key binds job ID, sequence, symbol, side, quantity and plan version.
- Completed slices are excluded from retry selection.
- Same key with different request hash is non-retryable
  `IDEMPOTENCY_CONFLICT`.

The delivery model is at least once. Database uniqueness, stable slice keys and
durable Mock Router receipts provide effectively-once business effects; this is
not strict exactly-once delivery.

## Transactional outbox and worker recovery

Batch settlement and every non-zero ExecutionJob commit in the same SQLAlchemy
transaction. An injected failure after settlement insertion rolls both back.
Zero or sub-`0.00000001` exposure creates no job.

The worker uses an atomic conditional `UPDATE` to claim one job with a lease and
version increment. SQLite is supported as a safe single-host/small-worker MVP:
two concurrent workers do not both claim the same job in the tested race.
This is not a claim of distributed queue semantics; a production multi-host
deployment should use a database with row locking or a dedicated queue.

Planning is persisted once. Retries reuse the existing slices and idempotency
keys. A Mock Router receipt commits independently before the worker marks the
slice complete. The crash test stops at exactly that boundary; after lease
expiry, a new worker finds the same receipt and does not execute a duplicate
fill.

Retry rules:

- retryable: temporary Router unavailable/timeout/network/gas simulation errors;
- non-retryable: invalid request, unsupported pair, permission/approval failure,
  or idempotency content conflict;
- exponential backoff: `base_ms * 2 ** (job_attempt - 1)`;
- no real sleep in retry tests; a Fake Clock advances `next_attempt_at`;
- exhausted or non-retryable work enters `DEAD_LETTER`;
- every slice outcome is stored in `execution_attempts`;
- partial completion retries only non-completed slices.

## Router and noise safety

Required/default configuration:

```text
EXECUTION_ROUTER=mock
SIMULATED_FUNDS_ONLY=true
ENABLE_NOISE_ORDERS=false
```

Application/worker startup rejects a non-Mock Router or real-funds mode.
Uniswap V3 and 1inch adapter source remains present but is not loaded by
default. Tests perform no RPC, wallet, 1inch or Uniswap access.

Noise is off by default and production rejects enabling it. The durable worker
never adds noise slices; all persisted slices have `synthetic=false`. Existing
NoiseGenerator code is retained solely for explicit simulation tests and does
not affect ledger, PnL, balances, or normal E2E execution.

## Audit queries

Added query capabilities:

- `/lifecycle/{trace_id}`: verified Intent and job summaries;
- `/execution/jobs/{job_id}`: job, slices, attempts and receipts;
- `/settlements/{settlement_id}/execution`: jobs for a settlement.

Responses retain proof digest, commitment, provider, versions and verification
state, but omit Witness plaintext, proof body, private key material,
`signal_reason`, and private strategy reasoning.

## Test results

Collection:

```text
pytest --collect-only -q -p no:cacheprovider
197 tests collected in 3.01s
```

Final non-EZKL baseline:

```text
pytest -q -m "not ezkl" -p no:cacheprovider
196 passed, 1 deselected, 1 warning in 9.14s
```

Phase-3 lifecycle/worker suite:

```text
pytest tests/test_execution_lifecycle.py -q -p no:cacheprovider
24 passed, 1 warning in 5.85s
```

Order-independent Phase-2 E2E regression:

```text
pytest tests/integration/test_cipher_mesh_e2e.py -q -p no:cacheprovider
10 passed, 1 warning in 2.90s
```

Compilation and whitespace checks:

```text
python -m compileall -q src tests run_agents.py
passed

git diff --check
passed
```

Phase 2 had 173 collected tests. Phase 3 has 197, a net increase of 24
independent test cases. Parameterized cases and end-to-end cases cover all 34
required scenarios, including HOLD, proof failures, replay/races, zero and
partial exposure, rollback, deterministic slicing, retries, dead letter,
partial recovery, crash after Router receipt, worker restart, dual claims,
Router/noise safety, BUY/SELL execution, internal-only settlement, side-effect
freedom and trace lifecycle queries.

## Complete E2E examples

- BUY: authenticated Fixture receipt -> durable Intent -> unmatched BUY
  exposure -> ExecutionJob -> three stable slices -> Mock receipts ->
  `COMPLETED`.
- SELL: same path with SELL exposure and receipts.
- Fully internal match: settlement persists, net exposure is zero and Layer 3
  receives no job.
- Invalid/expired/mismatched proof: HTTP 403 and row counts remain zero for
  Intent, settlement and job.

## Real EZKL result

The real test remains separate and was not removed or weakened:

```text
pytest -q -m "ezkl" -p no:cacheprovider
1 failed, 196 deselected, 4 warnings in 4.98s
```

Root cause remains the known EZKL quantization/decomposition failure, followed
by a PyO3 Rust panic:

```text
[tensor] decomposition error: integer ... is too large to be represented
by base 16384 and n 2

ezkl:EZKL_PANIC: setup triggered a PyO3 Rust panic;
the current process must be treated as unsafe
```

No EZKL quantization parameter or subprocess isolation change was made.

## Remaining risks

- Real EZKL setup still fails and a PyO3 panic makes the process unsafe.
- SQLite claim semantics are suitable for this single-host MVP, not a
  distributed high-throughput worker fleet.
- Claim lease duration and retry policy are static configuration in code.
- Schema creation uses `create_all`; a production deployment needs migrations.
- BatchAuction arithmetic remains the existing float implementation. New
  persistence and near-zero decisions use Decimal strings and an explicit
  threshold, but the matching engine itself was not rewritten.
- In-memory recent batch result and legacy order-book views are convenience
  caches; durable lifecycle queries are the recovery source.
- Real Router adapters remain unverified and intentionally disabled.

## Stage decision

Phase 3 acceptance is met for Fixture Proof, simulated funds and Mock Router.
The project may enter the Agent protocol/role refactor phase without changing
this execution contract. It is not ready for real-funds production deployment
until EZKL isolation/setup, migrations, distributed claim semantics and live
Router security review are completed.
