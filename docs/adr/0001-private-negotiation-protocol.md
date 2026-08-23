# ADR 0001: Private Negotiation Protocol as the Primary Product Boundary

- Status: Accepted for implementation
- Date: 2026-08-22 (UTC+8)
- Baseline: `d305d406e71b60569fb1a82f8ec2e62dc2752792`
- Branch: `innovatex-final-private-negotiation`

## Context

The frozen CipherMesh implementation has a safe and well-tested compatibility
path in which complete demo intents enter a Layer 2 batch, are internally
matched, and automatically produce a Mock Router job for non-zero residual
exposure. That path is useful regression evidence, but its operator-facing
story can imply that CipherMesh observes both principals' private mandates and
acts as a trusted central coordinator.

The intended product boundary is different. Independently authorized agents
retain complete mandates locally and negotiate with one another through a
protocol that transports bounded disclosures, verifies authority and
feasibility evidence, prevents replay, records a jointly accepted agreement,
and exposes settlement adapters. CipherMesh verifies and persists what the
agents jointly agreed; it does not decide the agreement for them.

## Decision

CipherMesh will introduce an independent `src.private_negotiation` bounded
context and make `/private-negotiation` the primary product demo.

The new path follows these rules:

1. Complete mandates remain in agent-local adapters and never enter the
   negotiation API, CipherMesh persistence, structured events, or frontend
   payloads.
2. CipherMesh-visible state is limited to mandate commitments, identities,
   coarse compatibility tags, bounded public offers, proof receipts, nonces,
   deadlines, public terms, agreement artifacts, residual positions, and
   settlement receipts.
3. Both participants must commit to and sign the same session-scoped canonical
   terms digest before an `AgreementArtifactV1` can be finalized.
4. Negotiation proofs use an explicit provider boundary. The accepted demo is
   `proof_mode=FIXTURE`, `zk_status=SIMULATED`, and
   `real_zk_negotiation=false`.
5. Partial agreement is independently final. The agreed portion can settle
   while the residual is returned to its originating agent.
6. No residual `ExecutionJob` is created until the residual owner submits a
   validated explicit action such as `DIRECT_ROUTE_MOCK` or
   `DELEGATE_EDGE_EXECUTION_MOCK`.
7. The frozen `/netting` implementation remains unchanged as a Legacy /
   Compatibility Path. Its automatic Mock Router behavior is not reused as the
   semantics of the new primary path.

The lifecycle vocabulary remains:

```text
Sign -> Propose -> Commit -> Validate -> Allocate -> Settle
```

In the new context, `Allocate` means materializing the bilateral terms that
both agents accepted. It does not mean a coordinator deciding allocation from
private inputs.

## Security and trust boundaries

- `DynamicAgentRuntime` remains the only recommended Agent Runtime.
- Existing Risk, HITL, signed approval, proof, Layer 2 transaction, Outbox,
  worker recovery, testnet contract, Strategic Arena, and Ether Lattice
  boundaries remain intact.
- Session, participant, offer, proof, agreement, and residual nonces are scoped
  and unique. Canonical digests bind schema version, environment, session,
  participant, terms, nonce, and deadline.
- Agreement signatures are verified against participant-bound signer
  identities. Wrong signer, different terms, expiry, cross-session replay,
  tampering, and nonce replay fail closed.
- Fixture proofs are deterministic test evidence, not ZK proofs. The existing
  Bollinger EZKL circuit is not evidence for private negotiation.

## Compatibility

No existing endpoint or database behavior is removed. `/netting`, legacy graph
adapters, current Layer 2 settlement, residual outbox behavior, and testnet
Settlement V1 remain available and are labeled compatibility surfaces.

New modules may depend on public persistence and execution interfaces. The
frozen compatibility path must not depend on the new benchmark/demo fixtures,
and the production runtime must not depend on frontend or evaluation code.

## Consequences

Positive consequences:

- Product language matches the actual intended authority boundary.
- Private mandate data has a testable non-ingress rule.
- Agreement finality and residual ownership become distinct durable objects.
- Residual external execution becomes an explicit principal-controlled action.

Costs and limitations:

- More protocol states, persistence, signatures, and replay controls are
  required than in the fixed compatibility demo.
- The current negotiation proof is simulated Fixture evidence.
- No MPC, TEE, private matching circuit, public Sepolia deployment, real Router,
  real funds, or distributed production database is introduced by this ADR.

## Required product statements

> CipherMesh does not coordinate agents on their behalf. It gives independently authorized agents a private and verifiable space to coordinate with each other.

> Authority never leaves the Principal.

> CipherMesh is not the coordinator. It is the protocol through which agents coordinate.

> When agents reach only a partial agreement, CipherMesh finalizes the agreed portion and returns the residual to the originating agent.
