# Engineering audit

## Classification

- ACTIVE: `src/agent_runtime`, `src/agent_protocol`, reusable capabilities in
  `src/agents`, `src/privacy`, `src/layer2_cow`, `src/layer3_stealth`,
  `src/evaluation`, `src/cli.py`, FastAPI and `frontend/`.
- COMPATIBILITY: `run_agents.py`, `src.agent_protocol.workflow`, legacy
  `src.agents.run_pipeline`.
- DEPRECATED: `src/layer1_perception`; retained state skeleton, no production
  import discovered.
- EXPERIMENTAL: `experiments/ezkl`.
- UNUSED: none removed in Phase 8.

Searches covered imports, tests, CLI, documentation, configuration and dynamic
module references before classification. No architecture rewrite or deletion
was justified.

## External network boundaries

CCXT exchange connectivity, optional LLM HTTP, legacy Layer-2 HTTP dispatch,
Web3/RPC and 1inch adapters exist. The recommended demos select Offline
Research, Fixture or explicitly real EZKL, Mock Router and simulated funds.

## Generated state

`.runtime/`, Demo databases, frontend build output, evaluation runs, EZKL
PK/SRS/model/proofs and caches are ignored. Only small reviewed experiment
summaries remain versionable.
