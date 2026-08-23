# Architecture Boundaries

## Primary product boundary: private negotiation

CipherMesh is not the coordinator. It is the protocol through which agents
coordinate. Complete mandates remain in agent-local state; the new
`src.private_negotiation` boundary persists only commitments, bounded offers,
simulated proof receipts, co-signed public terms, settlement and independently
owned residual decisions. See
[`PRIVATE_NEGOTIATION_ARCHITECTURE.md`](PRIVATE_NEGOTIATION_ARCHITECTURE.md).

The persistent execution path below remains authoritative infrastructure. In
the new product path it receives a residual `ExecutionJob` only after an
explicit, validated Mock residual action. The old automatic behavior is scoped
to the Legacy Netting compatibility path.

CipherMesh has one authoritative offchain execution path and two deliberately
non-authoritative demonstration surfaces. These boundaries are dependency
rules, not only documentation labels.

## A. Authoritative Runtime

`src.agent_runtime.DynamicAgentRuntime` is the only recommended Agent runtime.
It owns bounded planning, Task state, Artifact references, Risk/HITL transitions,
budgets, checkpoints, node Journal, recovery, and resume validation.

`src.agents` supplies deterministic Research, Quant, and Risk capabilities; it
is not a second runtime. `run_agents.py` and
`src.agent_protocol.workflow.run_fixed_collaboration` are compatibility and
evaluation adapters. New product behavior must not be added to them.

`src.layer1_perception` is a deprecated early state skeleton. It is retained for
schema compatibility only. Production modules must not import it.

## B. Persistent execution paths

Primary Private Negotiation path:

```text
agent-local mandates
-> commitments + bounded offers + Fixture proof envelopes
-> matching terms digests + two EIP-712 agent signatures
-> immutable AgreementArtifactV1
-> settlement of the agreed portion
-> residual returned to the originating agent
-> optional ExecutionJob only after an explicit residual action
```

Legacy Netting compatibility path:

```text
DynamicAgentRuntime
-> Risk and Human/Signed Approval
-> ProofProvider validation
-> Layer 2 verified intent
-> persistent Settlement + Ledger + transactional Outbox
-> residual ExecutionJob
-> ExecutionWorker
-> DurableMockRouter
```

`src.layer2_cow.app:app` remains the compatible ASGI import. Application
assembly and cross-cutting HTTP behavior are in `application.py`; gateway
routes, background loops, and their existing compatibility state are in
`gateway.py`. The Settlement, residual ExecutionJob, and Outbox transaction
boundary remains in `lifecycle.py`.

The accepted path uses simulated funds and a Mock Router. Existing Uniswap V3
and 1inch adapter skeletons are not enabled by any accepted profile.

The opt-in `demo-testnet` profile extends only the internal-match branch:

```text
authoritative Layer 2 Settlement
-> immutable OnchainSettlementJob in the same transaction
-> buyer and selected-seller SettlementPlanV1 authorizations
-> Sepolia worker
-> CipherMeshTestnetSettlementV1 atomic test-asset DvP
-> confirmed receipt + canonical event + balance-delta reconciliation
```

The residual `BUY 20` continues through the existing `ExecutionJob` and
`DurableMockRouter`; it is never described as a public-chain or DEX fill.

## C. Strategic sandbox

`src.strategic_coordination` and `POST /api/strategic/arena` are a deterministic
mechanism demonstration. Responses declare:

```json
{
  "execution_scope": "DETERMINISTIC_SANDBOX",
  "settlement_effect": "NONE",
  "authoritative_for_funds": false
}
```

Its in-memory Resource Ledger does not replace the persistent Layer 2 Ledger.
Arena results must not write a Settlement, Outbox row, or ExecutionJob. The
browser selects an authoritative backend view and does not recompute allocation.

## D. Visual experiment

`/experiments/ether-lattice` is a read-only presentation backed only by
`frontend/src/etherLatticeData.ts`. It has no API client, wallet, WebSocket,
signature, settlement, or Router dependency. It may visualize the public
`Sign -> Propose -> Commit -> Validate -> Allocate -> Settle` vocabulary but is
not evidence that those actions occurred.

## Dependency direction

```text
operator UI -> API routers -> authoritative runtime / persistent execution
evaluation -> public runtime and protocol interfaces
strategic API -> strategic sandbox
Ether Lattice -> local presentation data
compatibility adapters -> current capabilities (never the reverse)
```

Production Runtime, settlement, and execution modules must not import benchmark
cases, the strategic sandbox, Ether Lattice, or deprecated Layer 1.
