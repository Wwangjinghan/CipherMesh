# Testnet claims and limitations

## Supported claim

CipherMesh can prepare a Layer-2-bound, dual-principal EIP-712 settlement plan,
persist it durably, and execute an atomic DvP of mock tBTC/tUSDC through an
opt-in Sepolia adapter. A job becomes `CONFIRMED` only after receipt, event,
digest, confirmation-depth, residual, and balance-delta reconciliation.

## Claims not made

- Test assets have no real value and this is not production custody.
- The residual 20 is handled by `DurableMockRouter`; no live DEX or real router
  is enabled.
- Matching is not private and this is not a dark pool or ZK matching system.
- Poseidon commitments are not constrained inside the current EZKL circuit.
- Strategic Arena remains a deterministic sandbox and cannot originate funds
  settlement.
- Ether Lattice remains a local read-only visual experiment without API,
  wallet, signature, WebSocket, contract, or transaction access.
- This release does not add full RBAC, KMS/HSM, distributed workers,
  PostgreSQL, cross-chain routing, or production operational readiness.

The fixture's 88.9% value means only `(100 + 80 - 20) / (100 + 80)` external
routed quantity reduction. It is not profit, cost savings, price improvement,
or general performance.
