# ZK Negotiation Proof Boundary

`NegotiationProofProvider` freezes the future adapter contract. The accepted
offline implementation is `FixtureNegotiationProofProvider`; a
`MockNegotiationProofProvider` exists for negative tests. API and UI output is
explicit:

```text
proof_mode=FIXTURE
zk_status=SIMULATED
real_zk_negotiation=false
```

The deterministic fixture envelope claims that authority, quantity, price,
funding/inventory, mandate lifetime, nonce and terms-digest constraints were
satisfied by the agent-local fixture. It binds those booleans to public
identity, session, commitment, offer, nonce, deadline and terms digest and can
detect tampering. It provides no zero-knowledge property.

CipherMesh does **not** claim that the existing Bollinger EZKL circuit proves a
private negotiation, that Poseidon is constrained inside such a circuit, or
that a signature/digest is a ZK proof. A future real provider must implement the
same public-input boundary and undergo a separate circuit, setup, key custody,
soundness and privacy review. MPC and TEE are not implemented.
