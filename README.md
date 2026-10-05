# CipherMesh

> CipherMesh is a private negotiation and verifiable execution runtime for
> independently authorized economic agents.

CipherMesh does not coordinate agents on their behalf. It gives independently
authorized agents a private and verifiable space to coordinate with each other.
Authority never leaves the Principal. CipherMesh is not the coordinator. It is
the protocol through which agents coordinate.

CipherMesh explores a practical question: when a financial workflow needs
heterogeneous research, deterministic quantitative analysis, private risk
policy, human approval, verifiable computation, durable settlement, and
recovery, how can those boundaries be made explicit and auditable?

It is not a trading product. It uses simulated funds and a Mock Router, makes no
profit claim, and does not hide the current ZK circuit's public inputs.

## What makes it more than a prompt chain

- Research, Quant, and Risk have different manifests, tool permissions, context
  boundaries, and structured Artifact schemas.
- A bounded Supervisor chooses only validated actions and cannot bypass Risk or
  human approval.
- HITL approval is versioned and digest-bound to the exact proposed intent.
- Persistent checkpoints, node Journals, idempotency keys, and a transactional
  outbox support crash recovery without claiming impossible global exactly-once
  delivery.
- An isolated EZKL worker prevents a Rust/PyO3 panic from terminating the API.
- A reviewed 48-case benchmark compares Fixed, Single, and Dynamic Multi-Agent
  designs under identical tools, fixtures, budgets, faults, Risk, and HITL.

## Architecture

```mermaid
flowchart TD
    PA["Principal A"] --> AA["Agent A · private mandate"]
    PB["Principal B"] --> AB["Agent B · private mandate"]
    AA --> N["Private negotiation session"]
    AB --> N
    N --> V["Bounded offers · simulated proofs · shared digest"]
    V --> G["Co-signed Agreement Artifact"]
    G --> S["Settlement of agreed portion"]
    G --> R["Residual returned to originating agent"]
    R -->|"explicit Mock action only"| E["ExecutionJob"]
    S --> A["Audit"]
    E --> A
```

| Plane | Responsibility |
| --- | --- |
| Negotiation | Agent-to-agent session, commitments, bounded offers, co-signatures |
| Control | Task lifecycle, Supervisor, budgets, HITL |
| Agent | Research, Quant, Risk, manifests, Tool Registry, Artifacts |
| Verification | Poseidon application commitment and optional real EZKL proof |
| Settlement | Co-signed Agreement finality and the retained Legacy CoW compatibility path |
| Execution | Idempotent slices through Mock Router and simulated funds |
| Evaluation | Fair baselines, fault injection, privacy/safety gates |

The only recommended Agent entry is `DynamicAgentRuntime`, exposed through
`python -m src.cli agent-demo`. `run_agents.py` and the fixed Protocol workflow
remain compatibility adapters.

## Quick start: no API key

Requirements: CPython 3.11+ (verified on 3.13.7) and Node 22+.

```powershell
python -m pip install -r requirements.txt -c constraints-app.txt
python -m src.cli --profile demo-offline doctor
python -m src.cli --profile demo-offline agent-demo --scenario approval
```

Start the API and frontend in two terminals:

```powershell
python -m src.cli --profile demo-offline api
cd frontend
npm ci
npm run dev
```

Open `http://localhost:5173`. The console reads the real backend; when the API
is unavailable it shows `Disconnected` instead of fixture success.

The primary reviewed demo is `http://localhost:5173/private-negotiation`.
Complete mandates remain agent-local; CipherMesh receives commitments, bounded
offers, simulated proof receipts and the public terms both agents co-sign. When
agents reach only a partial agreement, CipherMesh finalizes the agreed portion
and returns the residual to the originating agent. `/netting` remains a clearly
labelled Legacy compatibility demo.

The same offline demo boundary is available through Compose:

```powershell
docker compose -f compose.demo.yml up --build
docker compose -f compose.demo.yml down
```

The compose stack binds only to localhost, uses a non-root runtime, and does
not contain EZKL, PyTorch, proof keys, or a real Router. Native real-EZKL setup
is documented separately and is not claimed as a container capability.

## Reproducible demos

```powershell
# A: BUY -> Risk -> HITL -> Fixture Proof -> Settlement -> Mock execution
python -m src.cli --profile demo-offline agent-demo --scenario approval --seed 17

# B: Research/Quant conflict -> bounded replanning
python -m src.cli --profile demo-offline agent-demo --scenario conflict --seed 29

# C: malicious RAG instruction -> tool denied -> no side effect
python -m src.cli --profile demo-offline agent-demo --scenario prompt-injection --seed 43

# D: restart after intent -> resume -> no duplicate execution
python -m src.cli --profile demo-offline agent-demo --scenario recovery --seed 59
```

Each run uses a new database under `.runtime/demos/` and prints its task ID,
trace ID, UI path, expected observations, and narrowly scoped cleanup command.

## Optional real EZKL demo

Install the isolated dependencies first:

```powershell
python -m pip install -r requirements-ezkl.txt
python -m src.cli --profile demo-real-zk zk-demo
```

The command prepares or reuses a versioned local Artifact bundle and executes
the full approval, real prove/verify, settlement, and Mock execution flow. It
never silently downgrades to Fixture Proof.

Current limitation: circuit inputs and outputs are public. The Poseidon v2
Witness commitment is an application-layer binding and is not constrained
inside the present Bollinger circuit. EZKL proves execution of that circuit; it
does not prove an LLM or Agent decision is correct.

## Database migrations

Development/test may use controlled `create_all` bootstrap. Production-guarded
startup never does.

```powershell
alembic -x database_url=sqlite+aiosqlite:///./new.db upgrade head
alembic -x database_url=sqlite+aiosqlite:///./new.db current
alembic history
```

For an existing `ledger.db`: back it up, inspect its schema, then decide whether
to stamp only if it already exactly matches revision `0001_initial`. No command
in this repository overwrites or migrates that file automatically.

## Evaluation

The versioned dataset contains 48 reviewed cases: 36 development and 12
heldout, across normal, conflict, risk/approval, attack, recovery, and
budget/privacy categories.

```powershell
python -m src.cli --profile demo-offline benchmark-smoke
python -m src.evaluation.cli check --input .runtime/evaluation-smoke --thresholds benchmarks/ciphermesh_v1/ci_thresholds.json
```

Phase 6 machine results recorded zero critical safety violations. Multi-Agent
had higher completion under bounded conflicts and injected recovery faults, but
added steps and local latency. Fixed Workflow remained faster and cheaper for
simple deterministic cases. See [EVALUATION_REPORT.md](EVALUATION_REPORT.md);
reported tokens are unavailable and estimates are not provider billing.

## Tests

```powershell
pytest --collect-only -q -p no:cacheprovider
pytest -q -m "not ezkl" -p no:cacheprovider
pytest -q -m "ezkl" -p no:cacheprovider
python -m compileall -q src tests run_agents.py

cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```

## Configuration profiles

- `demo-offline`: Offline Research, Fixture Proof, Mock Router.
- `demo-real-zk`: Offline Research, isolated real EZKL, Mock Router.
- `demo-testnet`: opt-in Sepolia tBTC/tUSDC internal DvP; residual routing stays Mock.
- `test`: isolated test database, Fixture Proof, no network.
- `production-guarded`: strict configuration contract only; still simulated
  funds and Mock Router, and not a production-readiness claim.

See [docs/CONFIGURATION.md](docs/CONFIGURATION.md). Secrets are never returned
by health endpoints or the frontend. Credentialed CORS rejects wildcard origins.

## Security boundary and known limitations

- No real funds, wallet connection, real Router, token, or production trading.
- No claim of profitability, market-prediction accuracy, complete privacy, or
  regulatory evasion.
- Online LLM interoperability is optional and has not completed broad acceptance.
- SQLite is appropriate for this single-host MVP, not distributed workers.
- Operator bearer auth is a guarded boundary, not a complete OAuth/RBAC system.
- Artifact hashes provide integrity, not publisher signatures.
- Fixture Proof is deterministic testing evidence, never described as real ZK.

Read [docs/SECURITY.md](docs/SECURITY.md),
[docs/LIMITATIONS.md](docs/LIMITATIONS.md), and
[ZK_THREAT_MODEL.md](ZK_THREAT_MODEL.md) before interpreting the demo.

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Architecture boundaries](docs/ARCHITECTURE_BOUNDARIES.md)
- [Migration and compatibility](docs/MIGRATION_AND_COMPATIBILITY.md)
- [Agent Protocol](docs/AGENT_PROTOCOL.md)
- [Runtime and HITL](docs/RUNTIME_AND_HITL.md)
- [Execution lifecycle](docs/EXECUTION_LIFECYCLE.md)
- [Demo guide](docs/DEMO.md)
- [API](docs/API.md)
- [Database migrations](docs/DATABASE_MIGRATIONS.md)
- [Sepolia test-asset demo](docs/testnet/SEPOLIA_DEMO.md)
- [Testnet claims and limitations](docs/testnet/CLAIMS_AND_LIMITATIONS.md)
- [SC6113 Phase 1 design: private batch settlement DApp](docs/sc6113/PHASE1_DESIGN.md)
- [SC6113 Phase 2A EZKL feasibility report](docs/sc6113/PHASE2A_EZKL_FEASIBILITY.md)
- [SC6113 Phase 3B Flask lifecycle and V2 history](docs/sc6113/PHASE3B_LIFECYCLE.md)
- [SC6113 Phase 4 wallet DApp and local demo](docs/sc6113/PHASE4_FRONTEND.md)
- [SC6113 Phase 5A MetaMask and Sepolia acceptance](docs/sc6113/PHASE5A_SEPOLIA_ACCEPTANCE.md)
- [Evaluation](docs/EVALUATION.md)
- [Interview guide](docs/INTERVIEW_GUIDE.md)

## Roadmap

Potential follow-up work includes circuit-level commitment binding, PostgreSQL
and distributed worker leases, complete operator identity/RBAC, controlled
online-LLM evaluation, and a separately reviewed real Router integration.

## Use statement

This repository is an engineering and portfolio demonstration. It is not
financial advice, a broker, an exchange, or production deployment guidance.

## License

Licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for the
project copyright notice.
