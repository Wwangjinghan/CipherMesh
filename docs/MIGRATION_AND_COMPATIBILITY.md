# Migration and Compatibility

## Supported entry points

The primary browser product route is `/private-negotiation`, backed by
`src.private_negotiation`. `/netting` is retained as a **Legacy / Compatibility
Path** with its frozen approval and automatic Mock residual behavior.

New Agent integrations use `DynamicAgentRuntime` through `python -m src.cli`.
The ASGI service remains `src.layer2_cow.app:app`; the module is now a thin
composition/compatibility entry and re-exports historical endpoint helpers used
by tests and older local integrations.

## Compatibility surfaces retained

- `run_agents.py`: legacy Bollinger CLI and optional Layer 2 dispatch.
- `src.agent_protocol.workflow.run_fixed_collaboration`: fixed-order evaluation
  baseline and compatibility workflow.
- `src.agents`: active deterministic Agent capabilities and legacy adapter.
- `src.layer1_perception`: deprecated state-schema skeleton.
- Direct imports such as `src.layer2_cow.app.submit_intent`, `intent_queue`, and
  `cow_ticker_loop`: retained while callers migrate to API/runtime interfaces.

Compatibility wrappers must not receive new product behavior. Fixes that alter
approval, proof, settlement, or execution semantics belong in the authoritative
modules and require the existing regression suites.

## Deprecated Layer 1 migration

| Legacy use | Replacement |
| --- | --- |
| `src.layer1_perception.state` | `src.agent_runtime.state` and protocol Artifacts |
| direct graph execution | `DynamicAgentRuntime` |
| free-form hand-off | typed Artifact and Tool Registry boundaries |
| process-local progress | persistent Runtime Store and checkpoints |

The deprecated package is not removed in this RC. Tests may import it to protect
historical schemas, but code under `src/` outside that package may not depend on
it. Removal requires a separately versioned migration after all external callers
have moved.

## Layer 2 module migration

- Old ASGI import: `src.layer2_cow.app:app` (still supported).
- Application factory: `src.layer2_cow.application.create_app`.
- Gateway router and background wiring: `src.layer2_cow.gateway`.
- Durable transaction behavior: `src.layer2_cow.lifecycle`.

No URL, response field, status code, error code, database transaction, or
idempotency rule is intentionally changed by this structural split.

Revision `0004_testnet_settlement` adds an opt-in internal test-asset DvP
outbox. It does not replace or reinterpret residual `ExecutionJob` rows.
`demo-offline`, `demo-signed`, `demo-real-zk`, `test`, and
`production-guarded` do not create on-chain jobs.

Revision `0005_private_negotiation` adds separate public-only session,
participant, offer, proof, acceptance, Agreement, settlement, residual, action
and event records. It does not reinterpret old Layer 2 Settlement rows or
modify the Legacy Netting path. Existing databases upgrade forward from 0004;
disposable migration tests cover both empty-to-head and 0004-to-head.

## Frontend migration rule

Routing, application shell, page components, shared components, and formatters
are separate modules. `frontend/src/App.tsx` remains the stable public import for
tests and `main.tsx`. Existing URLs and exported test helpers remain compatible.

Ether Lattice remains outside the operator shell on its independent route and
must not import the production API client.
