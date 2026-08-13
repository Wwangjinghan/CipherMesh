# Security

Hard boundaries in the current MVP:

- Tool permission is manifest ∩ task scope.
- Risk capsule and human approval are external non-bypassable gates.
- Approval is digest-, version- and expiry-bound.
- Proof verification precedes durable intent registration.
- Nonce, proof digest, task/order and Router idempotency keys prevent replay.
- EZKL executes in a one-request subprocess; panic and timeout fail closed.
- Artifact bundles use path confinement, digest Manifest and atomic promotion.
- UI never decides approval validity or directly calls a Router.

The API uses a narrow operator bearer boundary in production-guarded mode.
Complete OAuth, session management, key rotation, RBAC and audit identity
federation are future work.

Do not place secrets, private keys, mnemonics, databases, Witness/proof bodies,
PK/SRS, local absolute paths or frontend `.env` secrets in Git. Health and
Doctor output status only, never environment values.

See `ZK_THREAT_MODEL.md` for circuit-specific limits.
