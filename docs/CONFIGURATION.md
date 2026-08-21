# Configuration

`src.config.Settings` is the validated startup boundary. Profile files contain
only non-secret defaults under `config/profiles/`; process environment values
override them.

| Group | Variables |
| --- | --- |
| Application | `APP_ENV`, `LOG_LEVEL`, `DATABASE_URL`, `API_HOST`, `API_PORT`, `CORS_ALLOWED_ORIGINS` |
| Agent/RAG | `RESEARCH_MODE`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `RAG_CORPUS_PATH`, `RAG_TOP_K` |
| Proof | `PROOF_PROVIDER`, `ZK_WORK_DIR`, `EZKL_WORKER_PYTHON`, `EZKL_REPO_PATH`, `EZKL_ARTIFACT_ROOT`, `EZKL_ARTIFACT_MANIFEST`, `EZKL_WORKER_TIMEOUT_SECONDS`, circuit/model versions |
| Execution | `EXECUTION_ROUTER`, `SIMULATED_FUNDS_ONLY`, `ENABLE_NOISE_ORDERS` |
| HITL | `OPERATOR_AUTH_MODE`, `OPERATOR_TOKEN`, `APPROVAL_TTL_SECONDS`, operator IDs |
| Sepolia test assets | `TESTNET_RPC_URL`, chain/contract/token/principal addresses, confirmations, ABI path |

Security validation rejects real Router values, `SIMULATED_FUNDS_ONLY=false`,
credentialed wildcard CORS, incomplete online LLM mode, incomplete real EZKL,
Fixture/Mock Proof in production, missing production operator auth, and
production noise orders.

`production-guarded` means only that these configuration checks are strict. It
still uses Mock Router and simulated funds and is not a deployment-readiness
claim. Secrets use `SecretStr`, do not appear in public summaries, health
responses or frontend bundles.

`demo-testnet` is the only profile allowed to enable the Sepolia adapter. It is
fixed to chain ID `11155111`, requires all public addresses and RPC
configuration, and fails closed on incomplete configuration. Role and
submitter private keys are deliberately outside `Settings`; only the local CLI
or submitting worker reads their named process environment variables.

`LEDGER_DB_URL`, `MODEL_VERSION` and `CIRCUIT_VERSION` remain compatibility
aliases. New configuration should use `DATABASE_URL`,
`EZKL_MODEL_VERSION`, and `EZKL_CIRCUIT_VERSION`.
