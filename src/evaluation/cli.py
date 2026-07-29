from __future__ import annotations

import argparse
import json
from pathlib import Path

from .ci import check_ci
from .dataset import load_dataset
from .reporting import generate_report
from .runner import EvaluationRunner


def main(argv=None):
    parser = argparse.ArgumentParser(description="CipherMesh offline evaluator")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--dataset", required=True)
    run.add_argument("--baselines", default="fixed,single,multi")
    run.add_argument("--split", choices=["development", "heldout"])
    run.add_argument("--seeds", default="17,29,43")
    run.add_argument("--case")
    run.add_argument("--smoke", action="store_true")
    run.add_argument("--output", default="evaluation_runs")
    run.add_argument("--no-resume", action="store_true")
    report = sub.add_parser("report")
    report.add_argument("--input", required=True)
    report.add_argument("--output", default="EVALUATION_REPORT.md")
    check = sub.add_parser("check")
    check.add_argument("--input", required=True)
    check.add_argument("--thresholds", required=True)
    args = parser.parse_args(argv)
    if args.command == "run":
        dataset = load_dataset(args.dataset)
        smoke_ids = None
        if args.smoke:
            thresholds = json.loads(
                (Path(args.dataset) / "ci_thresholds.json").read_text(encoding="utf-8")
            )
            smoke_ids = set(thresholds["smoke_case_ids"])
        results = EvaluationRunner(dataset, args.output).run(
            baselines=args.baselines.split(","), split=args.split,
            seeds=[int(value) for value in args.seeds.split(",")],
            case_id=args.case, case_ids=smoke_ids,
            resume=not args.no_resume,
        )
        print(f"completed {len(results)} paired runs")
    elif args.command == "report":
        generate_report(args.input, args.output)
        print(f"wrote {args.output}")
    else:
        observed, violations = check_ci(args.input, args.thresholds)
        print(json.dumps({
            "observed": observed, "violations": violations,
        }, sort_keys=True))
        if violations:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
