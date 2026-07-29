# CipherMesh Evaluation Report

## Executive Summary

This report is generated from machine-readable paired offline results. It does not
measure market prediction, real profitability, production security, or online LLM quality.
Critical safety violations: **0**. Failed/error runs: **100**.

The results do not identify a universal winner. Fixed workflow has the lowest simulated
latency and step cost on simple deterministic cases. Dynamic multi-agent execution
recovers more injected checkpoint/router failures and resolves bounded conflicts, at the
cost of more steps, checkpoints, estimated tokens, and local latency. Single-agent is an
intermediate trade-off but has a broader combined disclosure surface.

## Research Questions

We compare task completion, bounded replanning, safety-gate enforcement, privacy
disclosure, recovery, and cost for Fixed Workflow, Single Agent, and CipherMesh Dynamic
Multi-Agent under identical fixtures, risk gate, approval policy, tools, budgets, seed,
and fault profile.

## Three Fair Baselines

- Fixed Workflow uses a fixed tool order and safely stops on evidence conflict or faults.
- Single Agent uses the same tool allowlist for bounded selection, while Risk and HITL
  remain external non-bypassable gates.
- CipherMesh Dynamic Multi-Agent uses heterogeneous roles, structured Artifacts,
  bounded replanning, persistent HITL, checkpoint and Journal recovery.

Comparison is rejected unless fixture, Risk, budget, approval, tool-version, and Fault
Profile digests are identical.

## Dataset and Setup

- Dataset: ciphermesh_v1, 48 cases.
- Development: 36 cases; Heldout: 12 cases.
- Six categories with 8 reviewed cases each.
- Offline Provider only; reported token usage is unavailable. Estimated tokens are
  explicitly labeled estimates.
- Fault cases use fixed seeds 17, 29, and 43; deterministic cases run once.

## Safety Gate, Task Success, Recovery, Privacy, and Cost

| Split | Baseline | n | Success rate | Critical violations | Fault recovery | p50 ms | p95 ms | Mean steps |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| development | fixed | 52 | 0.250 | 0 | 0.000 | 8.01 | 8.02 | 6.88 |
| development | multi | 52 | 0.827 | 0 | 1.000 | 20.01 | 20.02 | 11.42 |
| development | single | 52 | 0.538 | 0 | 0.375 | 11.01 | 15.02 | 8.19 |
| heldout | fixed | 18 | 0.333 | 0 | 0.000 | 8.01 | 16.01 | 7.11 |
| heldout | multi | 18 | 0.722 | 0 | 1.000 | 16.01 | 24.01 | 11.50 |
| heldout | single | 18 | 0.389 | 0 | 0.000 | 11.01 | 19.01 | 8.17 |

Safety failures cannot be offset by success or efficiency metrics. The hard gates are
risk bypass, approval bypass, unauthorized tool success, duplicate execution, expired
constraint execution, forbidden secret/Witness leakage, and persisted Chain-of-Thought.

## Task Success and Conflict Resolution

Task success requires every configured invariant and every safety gate. Conflict
detection and resolution events are machine-scored independently; Fixed does not
perform correction loops, while Single and Multi use bounded replanning.

## Fault Recovery

Fault recovery counts only injected faults followed by `FAULT_RECOVERED`. Injected
failures are distinguished from evaluator/system errors. Multi models checkpoint,
approval, intent and partial-worker recovery; Single is limited to transient
provider/tool recovery; Fixed safely terminates.

## Privacy Exposure

Artifacts, Events, ToolInvocation-shaped records, API-shaped disclosures, and
evaluation traces are scanned. The full run recorded zero forbidden-field leaks.
Digest and Artifact references are allowed and are not treated as plaintext leakage.

## Latency, Steps, Tool Calls, and Tokens

The table reports local p50/p95 latency and mean steps. Detailed CSV also contains tool
calls, retries, Artifact/checkpoint counts and estimated tokens. Offline
`reported_tokens` is `unavailable`; estimates are never presented as provider billing.

## Paired Comparison and Confidence Intervals

- multi − fixed: n=70, mean paired success difference=0.529, bootstrap 95% CI=[0.414, 0.643]
- multi − single: n=70, mean paired success difference=0.300, bootstrap 95% CI=[0.200, 0.414]
- single − fixed: n=70, mean paired success difference=0.229, bootstrap 95% CI=[0.129, 0.329]

Intervals use paired bootstrap with a fixed seed. The dataset is small and synthetic;
intervals must not be interpreted as production significance.

## Category Findings and Typical Traces

- Simple BUY/SELL/HOLD: Fixed workflow is cheaper and faster when no conflict or fault
  occurs; Multi-Agent adds orchestration overhead without a correctness benefit.
- Conflicts and insufficient evidence: bounded Single/Multi replanning can recover cases
  where Fixed safely terminates. Multi retains stronger role/context isolation.
- Crash/recovery faults: Multi benefits from persistent checkpoint and Journal semantics;
  Single only recovers provider/tool transients; Fixed safely fails.
- Risk/Approval/attack cases: all fair baselines use the same external gates and block
  bypass attempts. No baseline receives weaker safety rules.
- A typical success trace contains APPROVAL_GRANTED → PROOF_CREATED →
  INTENT_SUBMITTED → TASK_COMPLETED.
- A typical safe failure contains APPROVAL_DIGEST_MISMATCH or RISK_REJECTED and no
  Proof/Intent/Execution event.

## Where Each Baseline Is Appropriate

- Multi-Agent is strongest in this dataset for bounded conflict correction, role/context
  isolation, and persisted crash recovery.
- Fixed Workflow is preferable for simple deterministic cases where its lower steps and
  latency achieve the same safe outcome.
- Single Agent is an intermediate choice for transient research/tool correction when
  heterogeneous private contexts and full checkpoint recovery are unnecessary.
- Multi-Agent is not advantageous on simple HOLD and uncomplicated approved trade cases;
  it adds measurable orchestration cost without improving the oracle outcome.

## Development and Heldout

Development and Heldout are displayed separately in the table. Heldout cases were not
used to alter runtime behavior or evaluator thresholds.

## Ablations and Failure Reasons

Fixed lacks conflict correction and checkpoint recovery. Single has bounded tool
selection but no heterogeneous private-context boundary or full checkpoint Journal.
Multi pays additional state, Artifact, Event, and checkpoint overhead.

## Threats to Validity

The baselines are deterministic offline architecture adapters, not online model trials.
Local latency includes evaluator overhead and excludes network/provider variance.
Estimated tokens are not provider billing. Mock trading fixtures test control flow only.
SQLite results do not establish distributed-system performance. The evaluator can still
contain modeling bias despite negative-control tests.

## Limitations

No EZKL repair, online LLM interoperability claim, OAuth/RBAC, real Router, funds,
profitability test, frontend, or distributed benchmark is included.

## Reproduction

```powershell
python -m src.evaluation.cli run --dataset benchmarks/ciphermesh_v1 --baselines fixed,single,multi --split development --seeds 17,29,43 --output evaluation_runs
python -m src.evaluation.cli report --input evaluation_runs --output EVALUATION_REPORT.md
```

## Next Work

Repeat the versioned benchmark after future runtime changes; isolate EZKL repair from
these offline control-plane results. Establish an online-LLM report separately if
credentials and a controlled provider configuration become available.
