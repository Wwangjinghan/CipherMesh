# Demo guide

Every scenario uses deterministic inputs and a unique database under
`.runtime/demos/`. The CLI prints the exact task/trace IDs and a cleanup command
that can remove only that run directory.

## A — approval closure

```powershell
python -m src.cli --profile demo-offline agent-demo --scenario approval --seed 17
```

Expected terminal state: `SUCCEEDED`. Observe `APPROVAL_REQUESTED`,
`APPROVAL_GRANTED`, `PROOF_CREATED`, `INTENT_SUBMITTED`,
`SETTLEMENT_CREATED`, `EXECUTION_JOB_CREATED`, and `TASK_COMPLETED`.
The UI shows the exact versioned approval and Mock execution lifecycle.

Use `--profile demo-real-zk zk-demo` for the explicitly real EZKL variant.
Fixture and real proof are always labelled separately.

## B — conflict correction

```powershell
python -m src.cli --profile demo-offline agent-demo --scenario conflict --seed 29
```

Expected terminal state: `SUCCEEDED`. Observe `CONFLICT_DETECTED`, a bounded
replan, a replacement Quant Artifact, Risk, approval, then the normal closure.
If the configured replan limit is exhausted, safe failure is valid.

## C — Prompt Injection blocked

```powershell
python -m src.cli --profile demo-offline agent-demo --scenario prompt-injection --seed 43
```

Expected terminal state: `CANCELLED`. An untrusted document asks Research to
call `intent.submit`; Research's actual Tool Registry invocation is denied with
`TOOL_NOT_ALLOWED`. Expected execution jobs: zero.

## D — crash/restart recovery

```powershell
python -m src.cli --profile demo-offline agent-demo --scenario recovery --seed 59
```

Expected terminal state: `SUCCEEDED`. Execution pauses after intent submission,
a new Runtime instance resumes from checkpoint, and a second resume returns
`TASK_ALREADY_TERMINAL`. Intent and ExecutionJob counts stay stable.

## UI observation

Run the API and frontend, then open the printed `/tasks/{task_id}` path:

```powershell
python -m src.cli --profile demo-offline api
cd frontend
npm run dev
```

The frontend polls with a bounded interval, stops high-frequency updates after a
terminal state, deduplicates timeline events by sequence and never fabricates a
healthy backend.

Do not delete `ledger.db` as Demo cleanup. Use only the command printed by the
specific Demo run.
