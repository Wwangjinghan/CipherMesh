# CipherMesh

**Clearing Studio** · [Download the offline kit](https://raw.githubusercontent.com/Wwangjinghan/CipherMesh/product/investor-preview/studio/showcase/CipherMesh-Studio.zip) · [32-second scenario](studio/showcase/CipherMesh-challenge.mp4) · [Atomic rollback](studio/showcase/CipherMesh-demo.mp4) · [Build and verify](studio/README.md)

**Settlement lab** · Pick any of ten transfers and leave its allowance one token atom short. Run the signed batch on a local EVM, reconcile the rollback and retry, and download the receipt for independent verification. Open the offline kit and choose **Run the experiment**.

![Six-desk settlement lab](studio/showcase/experiment.png)

Six desks agree on a batch. One cuts its limit before signing. How much can still clear? Change the limit, compare up to 100 order sizes, then review the revised allocations before each simulated desk signs. Verify [one desk’s proof](studio/showcase/CipherMesh-case.desk.json) offline or replay the [entire batch](studio/showcase/CipherMesh-case.json) in a fresh local EVM.

Unzip the kit and open `brief.html` in Edge or Chrome. Choose English for the pilot brief. The interactive sandbox uses ephemeral keys and test assets. The separate rollback film has its [own receipt](studio/showcase/CipherMesh-receipt.json).

![Inspect one desk's signatures and Groth16 proof without its peers' raw orders](studio/showcase/proof.png)

The [original allocation preview](preview/README.md) is retained for comparison.
The sections below describe the wider CipherMesh runtime.

> CipherMesh is a private negotiation and verifiable execution runtime for
> independently authorized economic agents.

CipherMesh gives independently authorized participants a private negotiation
workspace in which they sign trading intents, submit verifiable evidence,
review personal batch allocations and authorize an atomic onchain exchange.
Authority remains with each participant wallet.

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
- A deterministic integer matcher prepares a multi-user batch without using
  floating point token amounts.
- Every participant signs both IntentV2 and the exact AllocationV2; MetaMask
  then submits explicit ERC-20 approval and settlement transactions.
- One non-custodial Solidity transaction settles the frozen batch atomically or
  reverts all transfers and replay state.
- A reviewed 48-case benchmark compares Fixed, Single, and Dynamic Multi-Agent
  designs under identical tools, fixtures, budgets, faults, Risk, and HITL.

## Architecture

```mermaid
flowchart TD
    W["Participant wallets"] --> I["Signed private IntentV2"]
    I --> Z["Offchain EZKL verification"]
    Z --> C["Application intent checks"]
    C --> M["Integer batch matching"]
    M --> A["Personal AllocationV2 signatures"]
    A --> P["Trusted verifier BatchPermit"]
    P --> S["Atomic ERC-20 DvP settlement"]
    S --> H["Receipt, events and personal history"]
```

| Plane | Responsibility |
| --- | --- |
| Negotiation | Wallet-signed private intents and personal allocation authorization |
| Control | Task lifecycle, Supervisor, budgets, HITL |
| Agent | Research, Quant, Risk, manifests, Tool Registry, Artifacts |
| Verification | Real offchain EZKL verification plus distinct application intent checks |
| Settlement | Batch-bound permits, contract invariants and atomic test-asset DvP |
| Compatibility | Agent tasks, bilateral fixtures, Legacy Netting and Strategic Arena research |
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

The primary product route is `http://localhost:5173/private-negotiation`.
Prepare its local test contracts, Flask service, proof artifacts and three
MetaMask wallets with the [Private settlement local runbook](docs/private-settlement/LOCAL_RUNBOOK.md).
The main flow uses real EZKL worker verification, separate application checks,
integer batch matching, personal allocation signatures, exact allowance and an
atomic test-asset settlement. Agent tasks, bilateral fixtures, Legacy Netting
and Strategic Arena remain under the Overview research tools disclosure.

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

- No production funds or production trading. The private settlement flow uses
  MetaMask and test-only ERC-20 assets on a local EVM or controlled testnet.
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
- [Private settlement protocol](docs/private-settlement/PROTOCOL.md)
- [Private settlement backend](docs/private-settlement/BACKEND.md)
- [Private settlement local runbook](docs/private-settlement/LOCAL_RUNBOOK.md)
- [Private settlement Sepolia runbook](docs/private-settlement/SEPOLIA_RUNBOOK.md)
- [Private settlement product flow](docs/private-settlement/PRODUCT_FLOW.md)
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
