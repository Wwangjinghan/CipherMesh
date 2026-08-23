# Private Negotiation Architecture

CipherMesh is a private negotiation and verifiable execution runtime for
independently authorized economic agents.

> CipherMesh does not coordinate agents on their behalf. It gives independently authorized agents a private and verifiable space to coordinate with each other.

> Authority never leaves the Principal.

> CipherMesh is not the coordinator. It is the protocol through which agents coordinate.

The primary product path is `POST /api/negotiations/...` and the browser route
`/private-negotiation`. Each Principal signs a private mandate for its own
agent. The agent-local adapter retains the complete mandate and exposes only a
domain-separated commitment, coarse compatibility tag, bounded public offer,
simulated proof envelope, nonce and deadline. CipherMesh records what both
agents sign; it does not choose their quantity or price.

```text
agent-local mandate A              agent-local mandate B
        | commitment/proof envelope       |
        +--------- private session --------+
                   bounded offers
                   shared terms digest
                   two EIP-712 signatures
                   AgreementArtifactV1
                   agreed settlement
                   independent residual
```

The canonical encoders bind schema version, environment, session, participant,
nonce, deadline and terms digest. A co-signed artifact is rejected for a wrong
agent, principal, signer, session, commitment, proof mode, deadline or digest.
Unique database constraints prevent nonce and digest replay; optimistic versions
protect Agreement and Residual transitions.

The six public lifecycle labels keep their established order:

1. **Sign** — a Principal authorizes its own agent; CipherMesh receives only a
   commitment and authority evidence.
2. **Propose** — agents exchange bounded offers with no settlement power.
3. **Commit** — both agents sign the same session-scoped terms digest.
4. **Validate** — signatures, proofs, nonce, deadline and digests are checked.
5. **Allocate** — the protocol records the jointly accepted artifact and a
   separate residual; it does not centrally choose an allocation.
6. **Settle** — only the agreed portion is settled.

The original `/netting` behavior remains a **Legacy / Compatibility Path** for
frozen demonstrations. It may still create a residual Mock execution job
automatically and must not be described as the new product architecture.
Strategic Arena remains a deterministic sandbox and Ether Lattice remains a
read-only visual experiment.

## Current implementation boundary

- single-process FastAPI and SQLite, not a distributed production deployment;
- Fixture negotiation proofs, not a real negotiation ZK circuit;
- no MPC or TEE;
- no public Sepolia deployment is claimed;
- residual route is Mock-only;
- no Dark Pool, private matching, real funds, or production-readiness claim.
