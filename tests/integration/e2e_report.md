# CipherMesh Fixture E2E Report

Updated: 2026-07-27

This report covers the ordinary CI E2E path. It uses
`FixtureProofProvider`; it does not claim that real EZKL is healthy.

## Result

```text
pytest tests/integration/test_cipher_mesh_e2e.py -q -p no:cacheprovider
10 passed, 1 warning in 2.64s
```

## Covered

- Authenticated fixture receipt verification.
- Layer 2 fail-closed rejection when proof binding is absent.
- Batch auction clearing and fill invariants.
- Ledger persistence and rehydration with an isolated database.
- Crash recovery with an unpersisted settlement.
- Deterministic shredding and counter-direction noise.
- Mock-backend stealth dispatch.
- Standalone test-node execution.
- Order-independent fixture/factory construction.
- Report construction without class-shared state.

## Proof boundary

The fixture receipt binds proof content, public inputs, witness commitment,
task/order IDs, nonce, versions, and expiry. Tampering is covered in
`tests/test_proof_provider.py`.

Real EZKL is isolated behind the `ezkl` marker:

```powershell
pytest -q -m "ezkl" -p no:cacheprovider
```

It currently fails during setup with the known decomposition/PyO3 panic and is
documented separately in `TEST_REPORT.md`.
