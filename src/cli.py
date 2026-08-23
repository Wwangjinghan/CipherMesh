"""Unified CipherMesh command line entry point."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import shutil
import sys
from pathlib import Path

from src.config import load_settings


def _json(value) -> None:
    print(json.dumps(value, indent=2, sort_keys=True, default=str))


def _prepare_real_zk(settings) -> Path:
    from src.privacy.ezkl_worker_client import EzklWorkerClient
    from src.privacy.proof_provider import reset_proof_provider_cache

    bundle = (
        Path(settings.ezkl_artifact_root)
        / settings.ezkl_circuit_version
        / settings.ezkl_model_version
    )
    manifest = bundle / "manifest.json"
    if not manifest.is_file():
        prices = [
            3_100.0 + 5.0 * math.sin(index) for index in range(19)
        ] + [2_800.0]
        setup = EzklWorkerClient(
            python_executable=settings.ezkl_worker_python or None,
            artifact_root=settings.ezkl_artifact_root,
            timeout_seconds=settings.ezkl_worker_timeout_seconds,
        ).setup(
            prices=prices,
            model_version=settings.ezkl_model_version,
            circuit_version=settings.ezkl_circuit_version,
        )
        if setup.manifest_path is None:
            raise RuntimeError("real EZKL setup did not produce a manifest")
        manifest = setup.manifest_path
    os.environ["EZKL_ARTIFACT_MANIFEST"] = str(manifest)
    os.environ["ZK_WORK_DIR"] = str(manifest.parent)
    reset_proof_provider_cache()
    return manifest


async def _doctor(settings) -> int:
    from src.health import component_health, static_doctor_checks
    from src.layer2_cow.db import close_db, init_db

    checks = static_doctor_checks(settings)
    try:
        await init_db()
        components = await component_health(settings)
        for name, value in components.items():
            checks.append({
                "name": name,
                "status": value["status"],
                "message": value["message"],
            })
    except Exception as exc:
        checks.append({
            "name": "database_startup",
            "status": "FAIL",
            "message": type(exc).__name__,
        })
    finally:
        await close_db()
    _json({
        "profile": settings.profile,
        "summary": settings.public_summary(),
        "checks": checks,
    })
    return 1 if any(item["status"] == "FAIL" for item in checks) else 0


async def _execution_worker(once: bool) -> int:
    from src.layer2_cow.db import close_db, init_db
    from src.layer3_stealth.worker import ExecutionWorker

    await init_db()
    worker = ExecutionWorker()
    if once:
        _json((await worker.run_once()).__dict__)
    else:
        print("CipherMesh execution worker started (Mock Router / simulated funds).")
        try:
            while True:
                result = await worker.run_once()
                await asyncio.sleep(0.1 if result.claimed else 0.5)
        except KeyboardInterrupt:
            pass
    await close_db()
    return 0


async def _bind_approver_key(settings, args) -> int:
    from src.agent_runtime.api import runtime
    from src.agent_runtime.models import ApproverKeyBinding
    from src.crypto_governance.approval import deployment_domain
    from src.layer2_cow.db import close_db, init_db

    await init_db()
    try:
        binding = await runtime.store.bind_approver_key(ApproverKeyBinding(
            approver_id=args.approver_id,
            signer_address=args.signer_address,
            key_version=args.key_version,
            deployment_domain=deployment_domain(
                settings.signature_project_id,
                settings.signature_deployment_id,
                settings.signature_environment,
            ),
            environment=settings.signature_environment,
        ))
        _json(binding.model_dump(mode="json"))
        return 0
    finally:
        await close_db()


async def _revoke_approver_key(settings, args) -> int:
    from src.agent_runtime.api import runtime
    from src.crypto_governance.approval import deployment_domain
    from src.layer2_cow.db import close_db, init_db

    await init_db()
    try:
        binding = await runtime.store.revoke_approver_key(
            approver_id=args.approver_id,
            key_version=args.key_version,
            deployment_domain=deployment_domain(
                settings.signature_project_id,
                settings.signature_deployment_id,
                settings.signature_environment,
            ),
            environment=settings.signature_environment,
        )
        _json(binding.model_dump(mode="json"))
        return 0
    finally:
        await close_db()


def _sign_and_submit(args) -> int:
    import httpx
    from eth_account import Account
    from eth_account.messages import encode_typed_data
    from eth_utils import to_checksum_address

    from src.crypto_governance.commitments import intent_commitment
    from src.crypto_governance.encoding import CanonicalIntentV1
    from src.crypto_governance.signatures import signature_digest

    private_key = os.getenv(args.key_env, "")
    if not private_key:
        raise SystemExit(f"private key environment variable is not set: {args.key_env}")
    account = Account.from_key(private_key)
    headers = {"X-Operator-Id": args.operator_id}
    if args.token_env:
        token = os.getenv(args.token_env, "")
        if not token:
            raise SystemExit(f"API token environment variable is not set: {args.token_env}")
        headers["Authorization"] = f"Bearer {token}"
    base = args.api_base.rstrip("/")
    package_url = f"{base}/agent/tasks/approvals/{args.approval_id}/signing-package"
    with httpx.Client(timeout=10, headers=headers) as client:
        response = client.get(package_url)
        if response.is_error:
            raise SystemExit(f"signing package request failed: {response.status_code} {response.text}")
        package = response.json()
        canonical = CanonicalIntentV1.model_validate(package["canonical_intent"])
        recomputed = intent_commitment(canonical, package["commitment_salt"])
        if recomputed != package["intent_commitment"]:
            raise SystemExit("COMMITMENT_MISMATCH: signing package failed local recomputation")
        if to_checksum_address(account.address) != to_checksum_address(package["expected_signer_address"]):
            raise SystemExit("SIGNER_MISMATCH: local key is not the expected approver key")
        summary = package["summary"]
        print("LOCAL DEMO SIGNER — NO PRODUCTION KEY CUSTODY")
        print(
            f"{args.decision.upper()} principal={summary['principal']} "
            f"{summary['side']} {summary['quantity']} {summary['asset']} "
            f"limit={summary['limit_price']} expiry={summary['expiry']} "
            f"commitment={recomputed[:14]}…"
        )
        if not args.yes and input("Type YES to sign and submit: ").strip() != "YES":
            print("Cancelled; no signature was submitted.")
            return 2
        decision = "APPROVED" if args.decision == "approve" else "REJECTED"
        typed_data = package["eip712"][args.decision]
        signed = Account.sign_message(
            encode_typed_data(full_message=typed_data), private_key=private_key
        )
        signature = "0x" + signed.signature.hex().removeprefix("0x")
        payload = {
            "approval_request_id": args.approval_id,
            "expected_version": package["approval_version"],
            "decision": decision,
            "reason_code": "LOCAL_DEMO_SIGNER",
            "signature_envelope": {
                "scheme": "EIP712_V1",
                "signature": signature,
                "key_version": package["key_version"],
            },
        }
        task_id = canonical.task_id
        result = client.post(
            f"{base}/agent/tasks/{task_id}/approval", json=payload
        )
        if result.is_error:
            raise SystemExit(f"approval submission failed: {result.status_code} {result.text}")
        body = result.json()
    _json({
        "approval_request_id": args.approval_id,
        "signer_address": account.address,
        "signature_digest": signature_digest(signature),
        "approval_status": body.get("approval_status"),
        "idempotent_replay": body.get("idempotent_replay", False),
        "disclosure": "LOCAL DEMO SIGNER",
    })
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="CipherMesh engineering CLI")
    parser.add_argument(
        "--profile",
        choices=["demo-offline", "demo-recording", "demo-signed", "demo-real-zk", "demo-testnet", "test", "production-guarded"],
        default=None,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    api = sub.add_parser("api", help="start the FastAPI backend")
    api.add_argument("--host")
    api.add_argument("--port", type=int)
    worker = sub.add_parser("execution-worker", help="run the durable Mock Router worker")
    worker.add_argument("--once", action="store_true")
    demo = sub.add_parser("agent-demo", help="run a reproducible simulated scenario")
    demo.add_argument(
        "--scenario",
        choices=["approval", "conflict", "prompt-injection", "recovery", "netting"],
        default="approval",
    )
    demo.add_argument("--seed", type=int)
    demo.add_argument("--proof", choices=["fixture", "ezkl"], default="fixture")
    clean = sub.add_parser("demo-clean", help="remove one explicit demo run")
    clean.add_argument("--run-id", required=True)
    sub.add_parser(
        "reset-recording-demo",
        help="back up and recreate only the dedicated demo-recording database",
    )
    sub.add_parser("zk-health", help="check the configured proof provider")
    sub.add_parser("zk-demo", help="run the approval demo with real EZKL")
    smoke = sub.add_parser("benchmark-smoke", help="run the offline smoke benchmark")
    smoke.add_argument("--output", default=".runtime/evaluation-smoke")
    strategic = sub.add_parser(
        "strategic-demo",
        help="run the deterministic side-effect-free finalist mechanism sandbox",
    )
    strategic.add_argument("--scenario", choices=["finalist"], default="finalist")
    strategic.add_argument("--seed", type=int, default=17)
    strategic_safety = sub.add_parser(
        "strategic-safety-demo",
        help="run the deterministic in-memory P2-B1 resource safety sandbox",
    )
    strategic_safety.add_argument("--scenario", choices=["finalist"], default="finalist")
    strategic_safety.add_argument("--seed", type=int, default=17)
    strategic_conditional = sub.add_parser(
        "strategic-conditional-demo",
        help="run the signed fixture conditional execution planning sandbox",
    )
    strategic_conditional.add_argument("--scenario", choices=["finalist"], default="finalist")
    strategic_conditional.add_argument("--seed", type=int, default=17)
    bind = sub.add_parser("approval-key-bind", help="bind an approver to a public EVM address")
    bind.add_argument("--approver-id", required=True)
    bind.add_argument("--signer-address", required=True)
    bind.add_argument("--key-version", type=int, required=True)
    revoke = sub.add_parser("approval-key-revoke", help="revoke a public approver key binding")
    revoke.add_argument("--approver-id", required=True)
    revoke.add_argument("--key-version", type=int, required=True)
    signer = sub.add_parser(
        "approval-sign-and-submit", help="sign one approval with an isolated local demo key"
    )
    signer.add_argument("--approval-id", required=True)
    signer.add_argument("--decision", choices=["approve", "reject"], required=True)
    signer.add_argument("--key-env", required=True)
    signer.add_argument("--operator-id", required=True)
    signer.add_argument("--expected-version", type=int, default=1)
    signer.add_argument("--api-base", default="http://127.0.0.1:8000")
    signer.add_argument("--token-env")
    signer.add_argument("--yes", action="store_true")
    sub.add_parser("doctor", help="validate the current engineering environment")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "strategic-demo":
        from src.strategic_coordination import run_finalist_demo

        _json(run_finalist_demo(scenario=args.scenario, seed=args.seed))
        return 0
    if args.command == "strategic-safety-demo":
        from src.strategic_coordination import run_finalist_safety_demo

        _json(run_finalist_safety_demo(scenario=args.scenario, seed=args.seed))
        return 0
    if args.command == "strategic-conditional-demo":
        from src.strategic_coordination import run_finalist_conditional_demo

        _json(run_finalist_conditional_demo(scenario=args.scenario, seed=args.seed))
        return 0
    selected_profile = args.profile
    if args.command == "zk-demo" or (
        args.command == "agent-demo" and args.proof == "ezkl"
    ):
        selected_profile = selected_profile or "demo-real-zk"
    settings = load_settings(selected_profile)
    settings.apply_compatibility_environment()

    if args.command == "reset-recording-demo":
        from src.recording import reset_recording_database

        root = Path(__file__).resolve().parents[1]
        _json(reset_recording_database(settings, workspace_root=root))
        return 0

    if args.command == "api":
        import uvicorn

        uvicorn.run(
            "src.layer2_cow.app:app",
            host=args.host or settings.api_host,
            port=args.port or settings.api_port,
            reload=False,
        )
        return 0
    if args.command == "execution-worker":
        return asyncio.run(_execution_worker(args.once))
    if args.command == "approval-key-bind":
        return asyncio.run(_bind_approver_key(settings, args))
    if args.command == "approval-key-revoke":
        return asyncio.run(_revoke_approver_key(settings, args))
    if args.command == "approval-sign-and-submit":
        return _sign_and_submit(args)
    if args.command in {"agent-demo", "zk-demo"}:
        from src.demo import run_demo

        scenario = "approval" if args.command == "zk-demo" else args.scenario
        proof = "ezkl" if args.command == "zk-demo" else args.proof
        if proof == "ezkl":
            _prepare_real_zk(settings)
        _json(asyncio.run(run_demo(scenario, seed=getattr(args, "seed", None), proof_provider=proof)))
        return 0
    if args.command == "demo-clean":
        root = (Path(".runtime") / "demos").resolve()
        target = (root / args.run_id).resolve()
        if target.parent != root or not target.name:
            raise SystemExit("invalid demo run id")
        if target.exists():
            shutil.rmtree(target)
        _json({"removed": args.run_id, "scope": ".runtime/demos"})
        return 0
    if args.command == "zk-health":
        from src.privacy.proof_provider import get_proof_provider

        health = get_proof_provider().health_check()
        _json({
            "provider": health.provider,
            "healthy": health.healthy,
            "status": health.status,
            "metadata": dict(health.metadata),
        })
        return 0 if health.healthy else 1
    if args.command == "benchmark-smoke":
        from src.evaluation.cli import main as evaluation_main

        evaluation_main([
            "run",
            "--dataset", "benchmarks/ciphermesh_v1",
            "--baselines", "fixed,single,multi",
            "--seeds", "17",
            "--smoke",
            "--output", args.output,
        ])
        return 0
    return asyncio.run(_doctor(settings))


if __name__ == "__main__":
    raise SystemExit(main())
