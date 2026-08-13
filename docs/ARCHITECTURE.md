# Architecture

```mermaid
flowchart TD
    T["Task"] --> S["Supervisor"]
    S --> R["Research Agent"]
    S --> Q["Quant Agent"]
    S --> K["Risk Policy Agent"]
    K --> H["Human Approval"]
    H --> Z["ZK Worker"]
    Z --> M["Matching & Settlement"]
    M --> E["Execution Worker"]
    E --> A["Audit & Evaluation"]
```

## Planes

- **Control Plane** — `src/agent_runtime`: bounded planning, budgets, state
  transitions, approvals, checkpoints and node Journal.
- **Agent Plane** — `src/agent_protocol` and reusable `src/agents` capabilities:
  manifests, Tool Registry, structured Artifacts and role isolation.
- **Verification Plane** — `src/privacy`: Poseidon v2 application commitments,
  Fixture Provider, and isolated real EZKL Worker.
- **Settlement Plane** — `src/layer2_cow`: verified intent replay boundary,
  internal matching, ledger and transactional outbox.
- **Execution Plane** — `src/layer3_stealth`: deterministic slices, leases,
  retry/dead-letter state, Mock Router receipts.
- **Evaluation Plane** — `src/evaluation` and `benchmarks/ciphermesh_v1`:
  three fair baselines, deterministic faults, hard safety gates and paired
  statistics.

The API and UI are operator surfaces, not decision authorities. All side
effects remain validated by the Runtime, Tool Registry, Risk capsule, approval
digest, Proof Provider and lifecycle idempotency boundaries.

## Entry points

| Status | Entry |
| --- | --- |
| ACTIVE | `python -m src.cli ...` |
| ACTIVE | `src.agent_runtime.DynamicAgentRuntime` |
| ACTIVE | `src.layer2_cow.app:app` |
| ACTIVE | `src.layer3_stealth.worker.ExecutionWorker` |
| ACTIVE | `python -m src.privacy.ezkl_worker` |
| ACTIVE | `python -m src.evaluation.cli` |
| COMPATIBILITY | `run_agents.py` |
| COMPATIBILITY | `src.agent_protocol.workflow.run_fixed_collaboration` |
| DEPRECATED | `src.layer1_perception` early skeleton |
| EXPERIMENTAL | `experiments/ezkl` |

`src/agents` is not a competing Runtime. It contains active deterministic
capabilities and the legacy pipeline adapter used by compatibility tests.
