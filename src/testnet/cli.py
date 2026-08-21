"""Local-only testnet authorization CLI.

Private keys are read from role-specific environment variables and are never
printed, persisted, or sent to the API.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os

from eth_account import Account
from eth_account.messages import encode_typed_data

from ..config import load_settings
from ..layer2_cow.db import init_db
from .adapter import Web3SepoliaAdapter
from .models import SettlementPlanV1, build_settlement_typed_data
from .service import attach_signature, get_job, get_job_for_settlement
from .worker import process_once


async def _run(args: argparse.Namespace) -> dict:
    settings = load_settings("demo-testnet")
    settings.apply_compatibility_environment()
    await init_db()
    if args.command == "prepare":
        result = await get_job_for_settlement(args.settlement_id)
        if result is None:
            raise RuntimeError("on-chain job not found; settle the coordinated batch first")
        return result
    if args.command == "verify":
        result = await get_job(args.job_id)
        if result is None:
            raise RuntimeError("on-chain job not found")
        return result
    if args.command == "sign":
        result = await get_job(args.job_id)
        if result is None:
            raise RuntimeError("on-chain job not found")
        role = args.role.upper()
        env_name = "TESTNET_BUYER_PRIVATE_KEY" if role == "BUYER" else "TESTNET_SELLER_PRIVATE_KEY"
        private_key = os.getenv(env_name, "")
        if not private_key:
            raise RuntimeError(f"{env_name} is required in the local process environment")
        plan = SettlementPlanV1.model_validate(result["plan"])
        typed = build_settlement_typed_data(
            plan, chain_id=result["chain_id"], verifying_contract=result["contract_address"]
        )
        signed = Account.sign_message(encode_typed_data(full_message=typed), private_key=private_key)
        signature = "0x" + signed.signature.hex()
        return await attach_signature(args.job_id, role, signature)
    if args.command == "submit":
        result = await process_once(Web3SepoliaAdapter(settings), settings, job_id=args.job_id)
        if result is None:
            raise RuntimeError("no ready on-chain job")
        return result
    raise RuntimeError("unsupported command")


def main() -> int:
    parser = argparse.ArgumentParser(description="CipherMesh Sepolia test-asset settlement")
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("settlement_id")
    sign = sub.add_parser("sign")
    sign.add_argument("job_id")
    sign.add_argument("role", choices=["BUYER", "SELLER", "buyer", "seller"])
    submit = sub.add_parser("submit")
    submit.add_argument("job_id")
    verify = sub.add_parser("verify")
    verify.add_argument("job_id")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(_run(args)), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
