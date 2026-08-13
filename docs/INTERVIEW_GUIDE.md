# Interview guide

## 30-second version

CipherMesh is a verifiable, privacy-aware multi-Agent coordination and
simulated execution system for high-stakes financial workflows. Research,
Quant and Risk use separate permissions and structured Artifacts; a bounded
LangGraph Supervisor coordinates them, digest-bound HITL gates side effects,
an isolated EZKL Worker optionally proves a deterministic circuit, and a
transactional outbox drives idempotent Mock execution. A 48-case fair benchmark
measures when that complexity helps and when a fixed workflow is cheaper.

## Two-minute version

The project separates reasoning roles from trusted safety services. Research
retrieves untrusted evidence but cannot trade; Quant computes a deterministic
signal; Risk owns private policy and issues a minimal expiring constraint.
The Supervisor can replan conflicts but only within action and budget limits.

BUY/SELL pauses in a persistent `WAITING_APPROVAL` state. Approval binds the
exact proposal, Risk/Signal Artifacts, constraint, version and expiry. Only
after approval does the Proof Provider run. Real EZKL is isolated in a
one-request subprocess because a PyO3 panic cannot be trusted inside the API
process. Layer 2 verifies and durably registers the intent, matches internally,
and commits residual exposure with an ExecutionJob in a transactional outbox.
The Worker uses deterministic slices and idempotency keys through a Mock Router.

The benchmark gives Fixed, Single and Multi identical tools, Risk, approval,
budgets, fixtures and faults. Multi performed better on bounded conflict and
recovery cases but used more steps and local latency; Fixed was preferable for
simple deterministic work. This is simulated and does not establish profit,
complete privacy or production readiness.

## Deep-dive questions

| # | Question | Concise answer | Code location | Boundary not to exaggerate | Likely follow-up |
| ---: | --- | --- | --- | --- | --- |
| 1 | Why Multi-Agent? | It isolates heterogeneous tools/context and permits measured conflict repair. | `src/agent_protocol/roles.py`, `src/agent_runtime/runtime.py` | Fixed is cheaper for simple cases. | Which benchmark categories benefit? |
| 2 | Why not a fixed workflow? | Evidence conflict and recoverable faults need bounded alternate actions. | `planner.py`, `EVALUATION_REPORT.md` | Dynamic routing is not universally better. | How is fairness enforced? |
| 3 | Why are not all modules Agents? | Risk, approval, proof and execution are trusted policy/services, not autonomous roles. | `constraints.py`, `proof_provider.py`, `lifecycle.py` | “Agent” is not a synonym for every function. | Where is the trust boundary? |
| 4 | How are loops bounded? | Step/tool/token/replan budgets plus terminal-state validation. | `agent_runtime/state.py`, `store.py` | A budget is safe termination, not task success. | Are budgets persistent? |
| 5 | How is Tool permission decided? | Manifest capability ∩ TaskSpec allowlist ∩ schema and Artifact requirements. | `agent_protocol/registry.py` | Supervisor cannot grant itself permission. | Are denied attempts audited? |
| 6 | How is Prompt Injection blocked? | Documents are untrusted payloads; Research lacks write tools and schema/registry checks run before execution. | `rag.py`, `roles.py`, Demo C | It does not solve every semantic injection problem. | What if an allowed read tool is abused? |
| 7 | How does HITL resist replay? | Exact digest, version, expiry, operator and idempotent resolution. | `agent_runtime/models.py`, `store.py` | Operator token is not full OAuth. | How are concurrent decisions handled? |
| 8 | Checkpoint versus memory? | Checkpoint is durable control state; no free-form hidden reasoning is stored. | `agent_runtime/store.py` | It is not long-term semantic memory. | What fields are intentionally absent? |
| 9 | Why transactional outbox? | Settlement and residual execution job commit atomically before external work. | `layer2_cow/lifecycle.py` | Router execution itself is outside the DB transaction. | How does retry work? |
| 10 | Why not claim exactly once? | Crashes and external systems require idempotency and fencing; the implementation proves bounded duplicate prevention only. | `layer3_stealth/worker.py` | Global exactly-once is not claimed. | What happens after receipt-before-commit? |
| 11 | How does Worker recovery work? | Lease, persisted slices/attempts, Router idempotency key, retry/dead letter. | `layer3_stealth/worker.py`, `db.py` | SQLite limits distributed concurrency. | How would PostgreSQL change it? |
| 12 | Why isolate EZKL? | Rust/PyO3 panic could terminate the host; one request per process contains it. | `ezkl_worker_client.py`, `ezkl_worker.py` | Isolation does not fix cryptographic bugs. | How are timeout and stderr handled? |
| 13 | What does ZK prove? | Correct execution of the versioned Bollinger circuit for its public inputs. | `zk_model.py`, `proof_provider.py` | Not LLM/Agent correctness or profitability. | Which inputs are public? |
| 14 | Why is Poseidon not a circuit constraint? | The receipt binds its digest at the application layer; the present circuit does not recompute it. | `witness_generator.py`, `ZK_THREAT_MODEL.md` | Do not claim price privacy. | What would circuit v3 require? |
| 15 | Is Multi better than Single? | In this dataset it improves conflict/recovery completion but costs more; no universal winner. | `EVALUATION_REPORT.md` | Synthetic offline results only. | What is the heldout result? |
| 16 | How is benchmark fairness enforced? | Digests require identical fixtures, Risk, budgets, approval, tools and faults. | `evaluation/baselines.py`, `schemas.py` | Evaluator modeling bias remains possible. | What are negative controls? |
| 17 | Biggest current limitation? | Simulated execution plus public ZK I/O and single-host SQLite. | `docs/LIMITATIONS.md` | Not production-ready. | Which limitation would you address first? |
| 18 | First production changes? | Strong identity/RBAC, PostgreSQL, secret management, circuit review, Router sandbox and operational controls. | `config.py`, migration/security docs | A config profile alone is insufficient. | How would rollout be staged? |
| 19 | Why not SQLite for distributed Workers? | Locking, lease contention and operational failover are insufficient for that topology. | `layer2_cow/db.py` | Current tests are single-host. | Which isolation level is needed? |
| 20 | Online LLM risks? | Schema drift, prompt injection, data disclosure, nondeterminism, availability, cost and provider retention. | `agent_protocol/rag.py`, `config.py` | Online mode is optional and not broadly accepted. | How would you evaluate it separately? |
