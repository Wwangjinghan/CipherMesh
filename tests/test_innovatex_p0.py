from __future__ import annotations

import asyncio
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import httpx
from sqlalchemy import func, select, update

from src.agent_protocol.common import utc_now
from src.agent_protocol.errors import ProtocolError
from src.agent_runtime.models import ApprovalDecision, ApprovalStatus
from src.agent_runtime.store import AgentEventRow, ApprovalRequestRow
from src.coordination import (
    CoordinationError, coordination_view, create_netting_demo,
    settle_coordination_batch,
)
from src.layer2_cow.db import (
    ExecutionReceiptRow, ProcessedIntentRow, close_db, get_session, init_db,
)
from src.layer2_cow.models import Intent, OrderSide
from src.layer2_cow.netting import calculate_exact_netting


def run(value):
    return asyncio.run(value)


@pytest.fixture(autouse=True)
def isolated_runtime(monkeypatch, tmp_path):
    run(close_db())
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv(
        "APPROVAL_TEST_OPERATORS",
        "test-operator,agent-a-approver,agent-b-approver",
    )
    monkeypatch.setenv("PROOF_PROVIDER", "fixture")
    monkeypatch.setenv("EXECUTION_ROUTER", "mock")
    monkeypatch.setenv("SIMULATED_FUNDS_ONLY", "true")
    monkeypatch.setenv("ENABLE_NOISE_ORDERS", "false")
    monkeypatch.setenv("RESEARCH_MODE", "offline")
    monkeypatch.setenv(
        "LEDGER_DB_URL",
        f"sqlite+aiosqlite:///{(tmp_path / 'p0.db').as_posix()}",
    )
    run(init_db())
    yield
    run(close_db())


def intent(side: str, amount: str, limit: str) -> Intent:
    return Intent(
        agent_id=f"agent-{side.lower()}", symbol="BTC/USDT",
        side=OrderSide(side), amount=float(amount), limit_price=float(limit),
        witness_hash=f"witness-{side}-{amount}",
    )


@pytest.mark.parametrize(
    ("intents", "matched", "net", "side"),
    [
        ([intent("BUY", "100", "65000"), intent("SELL", "80", "65000")], "80", "20", "BUY"),
        ([intent("BUY", "25", "65000"), intent("SELL", "25", "64000")], "25", "0", None),
        ([intent("BUY", "12", "62000"), intent("SELL", "7", "63000")], "0", "5", "BUY"),
    ],
)
def test_exact_netting_examples_and_invariants(intents, matched, net, side):
    result = calculate_exact_netting(intents)
    assert result.internal_matched_quantity == Decimal(matched)
    assert result.net_exposure == Decimal(net)
    assert result.net_side == side
    assert result.gross_buy == result.internal_matched_quantity + result.residual_buy
    assert result.gross_sell == result.internal_matched_quantity + result.residual_sell
    assert result.external_execution_quantity == abs(result.net_exposure)


def test_dual_principal_happy_path_matches_80_and_executes_only_buy_20():
    async def check():
        created = await create_netting_demo(17)
        assert created["status"] == "WAITING_APPROVAL"
        assert len(created["gross_intents"]) == 2
        assert len({item["agent"] for item in created["gross_intents"]}) == 2
        assert len({item["required_approver"] for item in created["gross_intents"]}) == 2

        for item in created["gross_intents"]:
            approval = await _approval(item["task_id"])
            state = await _approve(item["task_id"], approval, item["required_approver"])
            assert state.current_status.value == "WAITING_BATCH"

        ready = await coordination_view(created["batch_id"])
        assert ready["status"] == "READY_TO_SETTLE"
        settled = await settle_coordination_batch(created["batch_id"])
        assert settled["status"] == "EXECUTED"
        assert settled["net_exposure"]["gross_buy"] == "100"
        assert settled["net_exposure"]["gross_sell"] == "80"
        assert settled["net_exposure"]["internal_matched_quantity"] == "80"
        assert settled["net_exposure"]["residual_buy"] == "20"
        assert settled["net_exposure"]["residual_sell"] == "0"
        assert settled["net_exposure"]["external_execution_quantity"] == "20"
        assert settled["internal_match"]["buyer"] == "agent-a-principal"
        assert settled["internal_match"]["seller"] == "agent-b-principal"
        assert len(settled["execution_jobs"]) == 1
        assert settled["execution_jobs"][0]["side"] == "BUY"
        assert Decimal(settled["execution_jobs"][0]["quantity"]) == Decimal("20")

    run(check())


async def _approval(task_id: str):
    from src.agent_runtime.api import runtime
    return await runtime.store.get_approval(task_id)


async def _approve(task_id: str, approval, operator: str):
    from src.agent_runtime.api import runtime
    return await runtime.approve(
        task_id,
        ApprovalDecision(
            approval_request_id=approval.approval_request_id,
            expected_version=approval.version,
            decision=ApprovalStatus.APPROVED,
            operator_id=operator,
        ),
    )


def test_one_principal_cannot_approve_the_other_resource():
    async def check():
        created = await create_netting_demo()
        target = next(
            item for item in created["gross_intents"]
            if item["required_approver"] == "agent-b-approver"
        )
        approval = await _approval(target["task_id"])
        with pytest.raises(ProtocolError) as raised:
            await _approve(target["task_id"], approval, "agent-a-approver")
        assert raised.value.code == "APPROVAL_PRINCIPAL_MISMATCH"
        current = await _approval(target["task_id"])
        assert current.status == ApprovalStatus.PENDING
    run(check())


def test_rejected_or_missing_approval_cannot_enter_batch():
    async def check():
        from src.agent_runtime.api import runtime
        created = await create_netting_demo()
        first, second = created["gross_intents"]
        first_request = await _approval(first["task_id"])
        await runtime.approve(
            first["task_id"],
            ApprovalDecision(
                approval_request_id=first_request.approval_request_id,
                expected_version=first_request.version,
                decision=ApprovalStatus.REJECTED,
                operator_id=first["required_approver"],
            ),
        )
        second_request = await _approval(second["task_id"])
        await _approve(second["task_id"], second_request, second["required_approver"])
        with pytest.raises(CoordinationError) as raised:
            await settle_coordination_batch(created["batch_id"])
        assert raised.value.code == "BATCH_APPROVAL_REQUIRED"
        assert (await coordination_view(created["batch_id"]))["execution_jobs"] == []
    run(check())


def test_expired_approval_cannot_enter_batch():
    async def check():
        created = await create_netting_demo()
        target = created["gross_intents"][0]
        async with get_session() as session:
            async with session.begin():
                await session.execute(
                    update(ApprovalRequestRow).where(
                        ApprovalRequestRow.task_id == target["task_id"]
                    ).values(expires_at=int((utc_now() - timedelta(seconds=1)).timestamp() * 1000))
                )
        request = await _approval(target["task_id"])
        assert request.status == ApprovalStatus.EXPIRED
        with pytest.raises(ProtocolError) as raised:
            await _approve(target["task_id"], request, target["required_approver"])
        assert raised.value.code == "APPROVAL_EXPIRED"
    run(check())


def test_tampered_approval_binding_is_rejected_before_status_change():
    async def check():
        created = await create_netting_demo()
        target = created["gross_intents"][0]
        request = await _approval(target["task_id"])
        async with get_session() as session:
            async with session.begin():
                await session.execute(
                    update(ApprovalRequestRow).where(
                        ApprovalRequestRow.approval_request_id == request.approval_request_id
                    ).values(quantity="101")
                )
        tampered = await _approval(target["task_id"])
        with pytest.raises(ProtocolError) as raised:
            await _approve(target["task_id"], tampered, target["required_approver"])
        assert raised.value.code == "APPROVAL_BINDING_MISMATCH"
        assert (await _approval(target["task_id"])).status == ApprovalStatus.PENDING
    run(check())


def test_expired_proof_cannot_enter_shared_batch():
    async def check():
        created = await create_netting_demo()
        for item in created["gross_intents"]:
            await _approve(
                item["task_id"], await _approval(item["task_id"]),
                item["required_approver"],
            )
        async with get_session() as session:
            async with session.begin():
                await session.execute(
                    update(ProcessedIntentRow).where(
                        ProcessedIntentRow.coordination_batch_id == created["batch_id"]
                    ).values(expires_at=0)
                )
        with pytest.raises(CoordinationError) as raised:
            await settle_coordination_batch(created["batch_id"])
        assert raised.value.code == "BATCH_PROOF_EXPIRED"
        assert (await coordination_view(created["batch_id"]))["execution_jobs"] == []
    run(check())


def test_duplicate_and_concurrent_settlement_are_idempotent():
    async def check():
        created = await create_netting_demo()
        for item in created["gross_intents"]:
            await _approve(
                item["task_id"], await _approval(item["task_id"]),
                item["required_approver"],
            )
        first, second = await asyncio.gather(
            settle_coordination_batch(created["batch_id"]),
            settle_coordination_batch(created["batch_id"]),
        )
        assert first["execution_jobs"] == second["execution_jobs"]
        third = await settle_coordination_batch(created["batch_id"])
        assert third["execution_jobs"] == first["execution_jobs"]
        async with get_session() as session:
            receipt_count = (
                await session.execute(select(func.count()).select_from(ExecutionReceiptRow))
            ).scalar_one()
            events = (
                await session.execute(
                    select(AgentEventRow).where(
                        AgentEventRow.reason_code == created["batch_id"]
                    )
                )
            ).scalars().all()
        assert receipt_count > 0
        keys = [(event.task_id, event.event_type) for event in events]
        assert len(keys) == len(set(keys))
    run(check())


def test_direct_resume_cannot_bypass_shared_batch():
    async def check():
        from src.agent_runtime.api import runtime
        created = await create_netting_demo()
        target = created["gross_intents"][0]
        await _approve(
            target["task_id"], await _approval(target["task_id"]),
            target["required_approver"],
        )
        with pytest.raises(ProtocolError) as raised:
            await runtime.resume(target["task_id"])
        assert raised.value.code == "COORDINATION_REQUIRED"
    run(check())


def test_coordination_api_enforces_actor_and_returns_authoritative_read_model():
    async def check():
        from src.layer2_cow.app import app

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created_response = await client.post(
                "/api/coordination/demo",
                json={"deterministic_seed": 17},
                headers={"X-Operator-Id": "test-operator"},
            )
            assert created_response.status_code == 200
            created = created_response.json()
            target = created["gross_intents"][0]
            body = {
                "approval_request_id": target["approval_request_id"],
                "expected_version": target["approval_version"],
                "decision": "APPROVED",
                "reason_code": "API_TEST",
            }
            wrong = await client.post(
                f"/agent/tasks/{target['task_id']}/approval",
                json=body,
                headers={"X-Operator-Id": "agent-b-approver"},
            )
            assert wrong.status_code == 403
            assert wrong.json()["error_code"] == "APPROVAL_PRINCIPAL_MISMATCH"

            for item in created["gross_intents"]:
                approved = await client.post(
                    f"/agent/tasks/{item['task_id']}/approval",
                    json={
                        "approval_request_id": item["approval_request_id"],
                        "expected_version": item["approval_version"],
                        "decision": "APPROVED",
                        "reason_code": "API_TEST",
                    },
                    headers={"X-Operator-Id": item["required_approver"]},
                )
                assert approved.status_code == 200
            settled = await client.post(
                f"/api/coordination/{created['batch_id']}/settle",
                headers={"X-Operator-Id": "test-operator"},
            )
            assert settled.status_code == 200
            assert settled.json()["net_exposure"]["external_execution_quantity"] == "20"
            fetched = await client.get(
                f"/api/coordination/{created['batch_id']}",
                headers={"X-Operator-Id": "test-operator"},
            )
            assert fetched.json()["execution_jobs"] == settled.json()["execution_jobs"]
            privacy = await client.get(
                "/api/privacy/disclosure",
                headers={"X-Operator-Id": "test-operator"},
            )
            assert privacy.status_code == 200
            assert privacy.json()["implementation_boundary"]["poseidon_v2"].endswith(
                "not circuit-bound"
            )
            markdown = Path("docs/PRIVACY_DISCLOSURE_MATRIX.md").read_text(
                encoding="utf-8"
            )
            for role in privacy.json()["roles"]:
                assert role in markdown
            for row in privacy.json()["rows"]:
                assert row["field"] in markdown
    run(check())


def test_netting_cli_demo_is_isolated_reproducible_and_resettable(tmp_path):
    async def check():
        from src.demo import run_demo

        result = await run_demo(
            "netting", seed=17, proof_provider="fixture",
            runtime_root=tmp_path / "demos",
        )
        assert result["status"] == "EXECUTED"
        assert result["net_exposure"]["internal_matched_quantity"] == "80"
        assert result["net_exposure"]["external_execution_quantity"] == "20"
        assert result["execution_jobs"][0]["quantity"] == "20"
        assert result["frontend_path"].startswith("/netting/")
        assert (tmp_path / "demos" / result["run_id"] / "demo.db").is_file()
        assert result["cleanup"].endswith(result["run_id"])
    run(check())
