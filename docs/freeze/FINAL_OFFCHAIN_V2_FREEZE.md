# CipherMesh Final Offchain v2.0 Freeze

Freeze recorded: 2026-08-21 (UTC+8)

## Immutable baseline

- Annotated tag: `ciphermesh-final-offchain-v2.0`
- Tag target: `2c009d8e4bc12902aee711fe31f7c170a1fd460c`
- Source branch: `innovatex-final-freeze-candidate`
- Architecture RC branch created from the tag: `innovatex-final-architecture-rc`
- Main baseline, unchanged: `27f98f2b5e377bed1847068df28ad980a89e505e`
- Source upstream at freeze time: `origin/innovatex-final-freeze-candidate`
- Source worktree at freeze time: clean

The tag freezes the exact offchain candidate. This manifest lives on the later
architecture RC branch and intentionally does not change the tag target.

## Reproduced verification

Commands were run from the repository root unless stated otherwise.

```text
pytest --collect-only -q -p no:cacheprovider
561 tests collected in 19.17s

pytest -q -m "not ezkl" -p no:cacheprovider
560 passed, 1 deselected, 1 warning in 135.03s

cd frontend
npm test -- --reporter=verbose
3 test files passed, 60 tests passed
```

The only warning was the known third-party `websockets.legacy` deprecation
warning. The real-EZKL test was not executed as part of this freeze pass and is
not included in these results.

## Runtime and configuration

- Recommended runtime: `src.agent_runtime.DynamicAgentRuntime`
- Active API composition entry: `src.layer2_cow.app:app`
- Offchain demo profile: `demo-offline`
- Optional signed local demo profile: `demo-signed`
- Optional isolated native EZKL profile: `demo-real-zk`
- Test profile: `test`
- Guarded configuration contract: `production-guarded`
- Persistence: SQLite/SQLAlchemy/Alembic for the single-host MVP
- External execution in the accepted path: `DurableMockRouter` and simulated funds

`run_agents.py` and the fixed Agent Protocol workflow remain compatibility
adapters. `src/layer1_perception` remains a deprecated early skeleton.

## Frozen finalist fixture

```text
BUY 100
SELL 80
Internal match 80
External residual BUY 20
Exactly one residual ExecutionJob
```

The only accepted 88.9% statement is:

```text
(100 + 80 - 20) / (100 + 80) = 88.9%
88.9% external routed quantity reduction in the finalist fixture.
```

It is not a cost saving, profit, price improvement, or general performance
claim.

The public lifecycle semantics remain:

```text
Sign -> Propose -> Commit -> Validate -> Allocate -> Settle
```

## Capability boundaries

- The authoritative path is Dynamic Runtime -> Risk/HITL -> proof validation ->
  persistent Layer 2 settlement/outbox -> residual ExecutionJob -> Mock Router.
- `src/strategic_coordination` and `/api/strategic/arena` are a deterministic
  mechanism sandbox. They are not authoritative for funds or settlement.
- `/experiments/ether-lattice` is a read-only, local-data visual experiment. It
  has no API, wallet, WebSocket, signing, settlement, or execution connection.
- Poseidon v2 is an application-layer commitment and is not constrained inside
  the current EZKL Bollinger circuit.
- Fixture Proof is deterministic test evidence, not a real ZK proof.
- Current matching is not private. The current real-EZKL circuit has public
  inputs and outputs.
- P1-A signatures are local-demo approval authorization, not institutional key
  custody or a ZK policy proof.

## Prohibited claims

This frozen candidate is not a market predictor, automated trading product,
exchange, production clearing system, dark pool, private-matching system,
decentralized federation, or production-ready financial deployment. It does
not implement complete RBAC, KMS/HSM custody, distributed workers, a real
external Router, real-funds execution, or on-chain settlement. It does not
prove Agent correctness, profitability, truthfulness, or Nash properties.

No private key, API token, real wallet, real asset, contract address, or public
testnet transaction is part of this offchain freeze.
