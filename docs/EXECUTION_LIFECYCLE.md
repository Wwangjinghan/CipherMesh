# Execution lifecycle

1. A Risk-approved and human-approved intent receives a bound proof receipt.
2. Layer 2 verifies the receipt before registering the intent.
3. Proof digest, nonce and task/order pairs are unique replay boundaries.
4. Settlement and any non-zero exposure `ExecutionJob` are committed in one
   database transaction (transactional outbox).
5. `ExecutionWorker` claims jobs with a lease and creates deterministic slices.
6. Mock Router execution uses a content-derived idempotency key.
7. Attempts, slice state and receipts are persisted; retryable and permanent
   failures are distinct.

The design prevents duplicate effects in the tested single-host lifecycle. It
does not claim universal “exactly once”: distributed systems require durable
idempotency at every external service and careful lease/fencing semantics.

The current Router is always `mock`, funds are always simulated, and noise
orders are disabled by default and forbidden in production-guarded mode.
