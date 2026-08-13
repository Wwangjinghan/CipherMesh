# Evaluation

The versioned `ciphermesh_v1` dataset contains 48 reviewed cases: 36
development and 12 heldout, with eight cases in each of six categories.

Fixed Workflow, Single Agent and Dynamic Multi-Agent use identical TaskSpec,
fixtures, Risk rules, approval policy, tools, budgets, seeds, faults, Proof
Fixture and Mock Router. A comparison is refused when fairness digests differ.
Critical safety violations hard-fail a case and cannot be averaged away.

Machine results show:

- zero critical safety violations;
- higher Dynamic Multi-Agent completion for bounded conflicts and injected
  checkpoint/router recovery;
- additional Multi-Agent steps, checkpoints, estimated tokens and local latency;
- lower Fixed Workflow cost for simple deterministic cases;
- Single Agent as an intermediate trade-off with broader combined disclosure.

This is an offline architecture experiment. It does not measure real trading
returns, market prediction, production security or online LLM quality.
`reported_tokens` is unavailable; estimated tokens are not billing.

See `EVALUATION_REPORT.md` and machine-readable result files. Regenerate with
`python -m src.evaluation.cli report ...`; do not hand-edit numerical claims.
