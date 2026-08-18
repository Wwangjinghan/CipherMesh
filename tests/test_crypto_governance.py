from __future__ import annotations

import asyncio
import json

import pytest
import httpx
from eth_account import Account
from eth_account.messages import encode_typed_data
from pydantic import ValidationError
from sqlalchemy import select, update

from src.agent_protocol.common import utc_now
from src.agent_protocol.errors import ProtocolError
from src.agent_runtime.models import (
    ApprovalDecision, ApprovalStatus, ApproverKeyBinding, OperatorAuthorizer,
    SignatureMode,
)
from src.agent_runtime.runtime import DynamicAgentRuntime
from src.agent_runtime.store import ApprovalRequestRow, RuntimeStore
from src.config import clear_settings_cache, load_settings
from src.coordination import (
    coordination_view, create_netting_demo, settle_coordination_batch,
)
from src.crypto_governance.approval import deployment_domain
from src.crypto_governance.commitments import intent_commitment
from src.crypto_governance.encoding import CanonicalIntentV1, canonical_decimal
from src.layer2_cow.db import close_db, get_session, init_db


def run(value):
    return asyncio.run(value)


@pytest.fixture
def canonical() -> CanonicalIntentV1:
    return CanonicalIntentV1(
        deployment_domain="ciphermesh:local-demo:demo-signed",
        approval_request_id="approval-1",
        principal_id="principal-a",
        required_approver_id="approver-a",
        agent_id="supervisor-agent",
        task_id="task-1",
        intent_id="intent-1",
        asset="BTC/USDT",
        side="BUY",
        quantity="100.000",
        limit_price="65000.00",
        intent_version="1.0",
        policy_version="risk-v1",
        constraint_digest="a" * 64,
        approval_digest="b" * 64,
        expiry_unix_seconds=1787068800,
    )


def test_canonical_intent_golden_vector_and_field_order(canonical):
    assert canonical.canonical_bytes().decode() == (
        '{"agent_id":"supervisor-agent","approval_digest":"' + "b" * 64
        + '","approval_request_id":"approval-1","asset":"BTC/USDT",'
        '"constraint_digest":"' + "a" * 64
        + '","deployment_domain":"ciphermesh:local-demo:demo-signed",'
        '"domain":"CIPHERMESH_INTENT_AUTHORIZATION","expiry_unix_seconds":1787068800,'
        '"intent_id":"intent-1","intent_version":"1.0","limit_price":"65000",'
        '"policy_version":"risk-v1","principal_id":"principal-a","quantity":"100",'
        '"required_approver_id":"approver-a","schema_version":"1","side":"BUY",'
        '"task_id":"task-1"}'
    )
    assert intent_commitment(canonical, "0x" + "11" * 32) == (
        "0xc62e94b58eece70fc07d627a3d7514f825e08d1ae6cc77d9eab70fecda532154"
    )


@pytest.mark.parametrize("value", ["1e2", "1E2", "+1", "-0", "01", "1.", ".1"])
def test_canonical_decimal_rejects_ambiguous_forms(value):
    with pytest.raises(ValueError):
        canonical_decimal(value)


def test_canonical_decimal_rejects_float_and_silent_rounding(canonical):
    with pytest.raises(ValidationError):
        CanonicalIntentV1.model_validate({**canonical.model_dump(), "quantity": 0.1})
    assert canonical_decimal("0.10000000000000001") == "0.10000000000000001"


def test_canonical_rejects_unicode_extra_fields_and_wrong_time_unit(canonical):
    with pytest.raises(ValidationError):
        CanonicalIntentV1.model_validate({**canonical.model_dump(), "principal_id": "principаl-a"})
    with pytest.raises(ValidationError):
        CanonicalIntentV1.model_validate({**canonical.model_dump(), "unexpected": "field"})
    with pytest.raises(ValidationError):
        CanonicalIntentV1.model_validate({**canonical.model_dump(), "expiry_unix_seconds": -1})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("principal_id", "principal-b"), ("required_approver_id", "approver-b"),
        ("quantity", "101"), ("limit_price", "65001"),
        ("intent_version", "2.0"), ("policy_version", "risk-v2"),
        ("expiry_unix_seconds", 1787068801),
        ("deployment_domain", "ciphermesh:other:demo-signed"),
    ],
)
def test_each_critical_change_changes_commitment(canonical, field, value):
    salt = "0x" + "22" * 32
    changed = CanonicalIntentV1.model_validate({**canonical.model_dump(), field: value})
    assert intent_commitment(changed, salt) != intent_commitment(canonical, salt)


def test_commitment_is_deterministic_per_salt_and_salt_separates(canonical):
    first = "0x" + "33" * 32
    second = "0x" + "44" * 32
    assert intent_commitment(canonical, first) == intent_commitment(canonical, first)
    assert intent_commitment(canonical, first) != intent_commitment(canonical, second)


@pytest.fixture
def signed_env(monkeypatch, tmp_path):
    run(close_db())
    clear_settings_cache()
    monkeypatch.setenv("CIPHERMESH_PROFILE", "demo-signed")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("APPROVAL_SIGNATURE_MODE", "EIP712_V1")
    monkeypatch.setenv("SIGNATURE_PROJECT_ID", "ciphermesh")
    monkeypatch.setenv("SIGNATURE_DEPLOYMENT_ID", "pytest")
    monkeypatch.setenv("SIGNATURE_ENVIRONMENT", "demo-signed")
    monkeypatch.setenv("EIP712_CHAIN_ID", "31337")
    monkeypatch.setenv(
        "APPROVAL_TEST_OPERATORS",
        "test-operator,agent-a-approver,agent-b-approver",
    )
    database = f"sqlite+aiosqlite:///{(tmp_path / 'signed.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", database)
    monkeypatch.setenv("LEDGER_DB_URL", database)
    monkeypatch.setenv("PROOF_PROVIDER", "fixture")
    monkeypatch.setenv("EXECUTION_ROUTER", "mock")
    monkeypatch.setenv("SIMULATED_FUNDS_ONLY", "true")
    monkeypatch.setenv("ENABLE_NOISE_ORDERS", "false")
    monkeypatch.setenv("RESEARCH_MODE", "offline")
    run(init_db())
    yield
    run(close_db())
    clear_settings_cache()


async def _bind(store: RuntimeStore, approver: str, account, version: int = 1):
    settings = load_settings()
    return await store.bind_approver_key(ApproverKeyBinding(
        approver_id=approver,
        signer_address=account.address,
        key_version=version,
        deployment_domain=deployment_domain(
            settings.signature_project_id,
            settings.signature_deployment_id,
            settings.signature_environment,
        ),
        environment=settings.signature_environment,
    ))


async def _pending(runtime, approver="test-operator", account=None):
    account = account or Account.create()
    await _bind(runtime.store, approver, account)
    state = await runtime.create_task(
        scenario="BUY", execute=False,
        originating_principal_id="principal-a",
        required_approver_id=approver,
        coordination_batch_id="signed-batch",
    )
    request = await runtime.store.get_approval(state.task_id)
    package = await runtime.store.approval_signing_package(
        request.approval_request_id, approver, runtime.operator_authorizer
    )
    return state, request, package, account


def _envelope(package, account, decision="approve"):
    signed = Account.sign_message(
        encode_typed_data(full_message=package["eip712"][decision]),
        private_key=account.key,
    )
    return {
        "scheme": "EIP712_V1",
        "signature": "0x" + bytes(signed.signature).hex(),
        "key_version": package["key_version"],
    }


def _decision(request, envelope, status=ApprovalStatus.APPROVED):
    return ApprovalDecision(
        approval_request_id=request.approval_request_id,
        expected_version=request.version,
        decision=status,
        operator_id=request.required_approver_id,
        signature_envelope=envelope,
    )


def test_signed_approval_recovers_bound_signer_and_consumes_nonce(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        state, request, package, account = await _pending(runtime)
        assert request.signature_mode == SignatureMode.EIP712_V1
        assert package["commitment_salt"] not in json.dumps(
            {"public": request.model_dump(mode="json", exclude={"commitment_salt"})}
        )
        resolved = await runtime.approve(
            state.task_id, _decision(request, _envelope(package, account))
        )
        stored = await runtime.store.get_approval(state.task_id)
        assert resolved.current_status.value == "WAITING_BATCH"
        assert stored.verified_signer_address == account.address
        assert stored.signature_verified_at and stored.nonce_consumed_at
        assert await runtime.store.verify_signed_approval_evidence(
            request.approval_request_id
        ) == stored
    run(check())


def test_two_approvers_use_independent_keys(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        first = Account.create()
        second = Account.create()
        one = await _pending(runtime, "agent-a-approver", first)
        two = await _pending(runtime, "agent-b-approver", second)
        assert one[1].expected_signer_address != two[1].expected_signer_address
        await runtime.approve(one[0].task_id, _decision(one[1], _envelope(one[2], first)))
        await runtime.approve(two[0].task_id, _decision(two[1], _envelope(two[2], second)))
    run(check())


def test_same_demo_seed_never_derives_commitment_salt_or_nonce(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        account = Account.create()
        first = await _pending(runtime, account=account)
        second_state = await runtime.create_task(
            scenario="BUY", execute=False, deterministic_seed=17,
            originating_principal_id="principal-a",
            required_approver_id="test-operator",
            coordination_batch_id="another-signed-batch",
        )
        second = await runtime.store.get_approval(second_state.task_id)
        assert first[0].deterministic_seed == second_state.deterministic_seed == 17
        assert first[1].commitment_salt != second.commitment_salt
        assert first[1].authorization_nonce != second.authorization_nonce
        assert first[0].task_id != second_state.task_id
    run(check())


def test_missing_or_wrong_signature_fails_without_nonce_consumption(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        state, request, package, _account = await _pending(runtime)
        with pytest.raises(ProtocolError) as missing:
            await runtime.approve(state.task_id, _decision(request, None))
        assert missing.value.code == "SIGNATURE_REQUIRED"
        with pytest.raises(ProtocolError) as wrong:
            await runtime.approve(
                state.task_id, _decision(request, _envelope(package, Account.create()))
            )
        assert wrong.value.code == "SIGNER_MISMATCH"
        stored = await runtime.store.get_approval(state.task_id)
        assert stored.status == ApprovalStatus.PENDING
        assert stored.nonce_consumed_at is None
    run(check())


def test_demo_signed_missing_key_binding_fails_closed(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(
            scenario="BUY", required_approver_id="unbound-approver"
        )
        assert state.current_status.value == "FAILED"
        assert state.approval_request_id is None
        assert state.proof_receipt_ref is None
        assert state.layer2_intent_id is None
        assert any(
            getattr(error, "error_code", None) == "KEY_BINDING_NOT_FOUND"
            or (
                isinstance(error, dict)
                and error.get("error_code") == "KEY_BINDING_NOT_FOUND"
            )
            for error in state.error_history
        )
    run(check())


@pytest.mark.parametrize("field,value", [("quantity", "99"), ("limit_price", "1"), ("policy_version", "risk-v2")])
def test_authoritative_tamper_breaks_commitment(signed_env, field, value):
    async def check():
        runtime = DynamicAgentRuntime()
        _state, request, package, account = await _pending(runtime)
        async with get_session() as session:
            async with session.begin():
                await session.execute(update(ApprovalRequestRow).where(
                    ApprovalRequestRow.approval_request_id == request.approval_request_id
                ).values(**{field: value}))
        with pytest.raises(ProtocolError) as raised:
            await runtime.store.resolve_approval(
                request.task_id, _decision(request, _envelope(package, account)),
                OperatorAuthorizer(),
            )
        assert raised.value.code == "COMMITMENT_MISMATCH"
        assert (await runtime.store.get_approval(request.task_id)).nonce_consumed_at is None
    run(check())


def test_decision_and_domain_replay_fail(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        _state, request, package, account = await _pending(runtime)
        approve_signature = _envelope(package, account, "approve")
        with pytest.raises(ProtocolError) as decision_error:
            await runtime.store.resolve_approval(
                request.task_id,
                _decision(request, approve_signature, ApprovalStatus.REJECTED),
                OperatorAuthorizer(),
            )
        assert decision_error.value.code == "SIGNER_MISMATCH"
        altered = json.loads(json.dumps(package))
        altered["eip712"]["approve"]["domain"]["salt"] = "0x" + "99" * 32
        with pytest.raises(ProtocolError) as domain_error:
            await runtime.store.resolve_approval(
                request.task_id,
                _decision(request, _envelope(altered, account)),
                OperatorAuthorizer(),
            )
        assert domain_error.value.code == "SIGNER_MISMATCH"
    run(check())


def test_signature_cannot_cross_approval_requests(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        account = Account.create()
        first = await _pending(runtime, account=account)
        second_state = await runtime.create_task(
            scenario="BUY", execute=False,
            originating_principal_id="principal-a",
            required_approver_id="test-operator",
            coordination_batch_id="second-batch",
        )
        second_request = await runtime.store.get_approval(second_state.task_id)
        with pytest.raises(ProtocolError) as raised:
            await runtime.store.resolve_approval(
                second_state.task_id,
                _decision(second_request, _envelope(first[2], account)),
                OperatorAuthorizer(),
            )
        assert raised.value.code == "SIGNER_MISMATCH"
        assert (await runtime.store.get_approval(second_state.task_id)).nonce_consumed_at is None
    run(check())


def test_signed_reject_is_distinct_and_supported(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        state, request, package, account = await _pending(runtime)
        resolved = await runtime.approve(
            state.task_id,
            _decision(
                request, _envelope(package, account, "reject"),
                ApprovalStatus.REJECTED,
            ),
        )
        stored = await runtime.store.get_approval(state.task_id)
        assert resolved.current_status.value == "REJECTED"
        assert stored.status == ApprovalStatus.REJECTED
        assert stored.verified_signer_address == account.address
        assert stored.nonce_consumed_at is not None
    run(check())


def test_signature_deadline_uses_injected_clock_and_failure_is_atomic(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        _state, request, package, account = await _pending(runtime)
        runtime.store._clock = lambda: request.signature_deadline
        with pytest.raises(ProtocolError) as raised:
            await runtime.store.resolve_approval(
                request.task_id, _decision(request, _envelope(package, account)),
                OperatorAuthorizer(),
            )
        assert raised.value.code in {"APPROVAL_EXPIRED", "SIGNATURE_EXPIRED"}
        async with get_session() as session:
            row = await session.get(ApprovalRequestRow, request.approval_request_id)
        assert row.nonce_consumed_at is None
        assert row.status in {"PENDING", "EXPIRED"}
    run(check())


def test_malformed_and_high_s_signatures_are_rejected(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        _state, request, package, account = await _pending(runtime)
        malformed = _envelope(package, account)
        malformed["signature"] = "0x12"
        with pytest.raises(ProtocolError) as malformed_error:
            await runtime.store.resolve_approval(
                request.task_id, _decision(request, malformed), OperatorAuthorizer()
            )
        assert malformed_error.value.code == "SIGNATURE_MALFORMED"
        high_s = _envelope(package, account)
        raw = bytearray.fromhex(high_s["signature"][2:])
        from eth_keys.constants import SECPK1_N
        s = int.from_bytes(raw[32:64], "big")
        raw[32:64] = (SECPK1_N - s).to_bytes(32, "big")
        raw[64] = 27 if raw[64] == 28 else 28
        high_s["signature"] = "0x" + raw.hex()
        with pytest.raises(ProtocolError) as high_s_error:
            await runtime.store.resolve_approval(
                request.task_id, _decision(request, high_s), OperatorAuthorizer()
            )
        assert high_s_error.value.code == "SIGNATURE_MALFORMED"
    run(check())


def test_revoked_key_and_key_version_mismatch_fail(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        _state, request, package, account = await _pending(runtime)
        mismatch = _envelope(package, account)
        mismatch["key_version"] = 2
        with pytest.raises(ProtocolError) as version_error:
            await runtime.store.resolve_approval(
                request.task_id, _decision(request, mismatch), OperatorAuthorizer()
            )
        assert version_error.value.code == "KEY_VERSION_MISMATCH"
        settings = load_settings()
        await runtime.store.revoke_approver_key(
            approver_id=request.required_approver_id,
            deployment_domain=deployment_domain(
                settings.signature_project_id, settings.signature_deployment_id,
                settings.signature_environment,
            ),
            environment=settings.signature_environment,
            key_version=1,
        )
        with pytest.raises(ProtocolError) as revoked:
            await runtime.store.resolve_approval(
                request.task_id, _decision(request, _envelope(package, account)),
                OperatorAuthorizer(),
            )
        assert revoked.value.code == "KEY_REVOKED"
    run(check())


def test_identical_signed_retry_is_idempotent(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        _state, request, package, account = await _pending(runtime)
        decision = _decision(request, _envelope(package, account))
        first, first_idempotent = await runtime.store.resolve_approval(
            request.task_id, decision, OperatorAuthorizer()
        )
        second, second_idempotent = await runtime.store.resolve_approval(
            request.task_id, decision, OperatorAuthorizer()
        )
        assert not first_idempotent and second_idempotent
        assert first.signature_digest == second.signature_digest
        assert first.nonce_consumed_at == second.nonce_consumed_at
    run(check())


def test_concurrent_identical_submission_creates_one_decision(signed_env):
    async def check():
        runtime = DynamicAgentRuntime()
        _state, request, package, account = await _pending(runtime)
        decision = _decision(request, _envelope(package, account))
        results = await asyncio.gather(
            runtime.store.resolve_approval(request.task_id, decision, OperatorAuthorizer()),
            runtime.store.resolve_approval(request.task_id, decision, OperatorAuthorizer()),
            return_exceptions=True,
        )
        assert sum(not isinstance(item, Exception) for item in results) >= 1
        stored = await runtime.store.get_approval(request.task_id)
        assert stored.status == ApprovalStatus.APPROVED
        assert stored.nonce_consumed_at is not None
        async with get_session() as session:
            from src.agent_runtime.store import ApprovalEventRow
            events = (await session.execute(
                select(ApprovalEventRow).where(
                    ApprovalEventRow.approval_request_id == request.approval_request_id
                )
            )).scalars().all()
        assert len(events) == 1
    run(check())


def test_protected_signing_package_and_public_detail_redact_salt(signed_env):
    async def check():
        from src.layer2_cow.app import app

        runtime = DynamicAgentRuntime()
        state, request, _package, _account = await _pending(runtime)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            forbidden = await client.get(
                f"/agent/tasks/approvals/{request.approval_request_id}/signing-package",
                headers={"X-Operator-Id": "agent-b-approver"},
            )
            assert forbidden.status_code == 403
            allowed = await client.get(
                f"/agent/tasks/approvals/{request.approval_request_id}/signing-package",
                headers={"X-Operator-Id": request.required_approver_id},
            )
            assert allowed.status_code == 200
            assert allowed.json()["commitment_salt"] == request.commitment_salt
            detail = await client.get(
                f"/api/tasks/{state.task_id}/detail",
                headers={"X-Operator-Id": request.required_approver_id},
            )
            rendered = detail.text
            assert request.commitment_salt not in rendered
            assert "private_key" not in rendered
            assert detail.json()["approval"]["signature_mode"] == "EIP712_V1"
    run(check())


def test_signed_api_marks_exact_retry_as_idempotent(signed_env):
    async def check():
        from src.agent_runtime.api import runtime
        from src.layer2_cow.app import app

        state, request, package, account = await _pending(runtime)
        payload = {
            "approval_request_id": request.approval_request_id,
            "expected_version": request.version,
            "decision": "APPROVED",
            "reason_code": "API_SIGNED_TEST",
            "signature_envelope": _envelope(package, account),
        }
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            first = await client.post(
                f"/agent/tasks/{state.task_id}/approval", json=payload,
                headers={"X-Operator-Id": request.required_approver_id},
            )
            second = await client.post(
                f"/agent/tasks/{state.task_id}/approval", json=payload,
                headers={"X-Operator-Id": request.required_approver_id},
            )
        assert first.status_code == second.status_code == 200
        assert first.json()["idempotent_replay"] is False
        assert second.json()["idempotent_replay"] is True
    run(check())


def test_signed_dual_principal_netting_preserves_100_80_80_20(signed_env):
    async def check():
        from src.agent_runtime.api import runtime

        accounts = {
            "agent-a-approver": Account.create(),
            "agent-b-approver": Account.create(),
        }
        for approver, account in accounts.items():
            await _bind(runtime.store, approver, account)
        created = await create_netting_demo(17)
        for item in created["gross_intents"]:
            request = await runtime.store.get_approval(item["task_id"])
            package = await runtime.store.approval_signing_package(
                request.approval_request_id, request.required_approver_id,
                runtime.operator_authorizer,
            )
            await runtime.approve(
                item["task_id"],
                _decision(request, _envelope(package, accounts[request.required_approver_id])),
            )
        ready = await coordination_view(created["batch_id"])
        assert ready["status"] == "READY_TO_SETTLE"
        assert {item["signature_status"] for item in ready["gross_intents"]} == {"VERIFIED"}
        assert len({item["verified_signer_address"] for item in ready["gross_intents"]}) == 2
        settled = await settle_coordination_batch(created["batch_id"])
        assert settled["net_exposure"]["gross_buy"] == "100"
        assert settled["net_exposure"]["gross_sell"] == "80"
        assert settled["net_exposure"]["internal_matched_quantity"] == "80"
        assert settled["net_exposure"]["external_execution_quantity"] == "20"
        assert len(settled["execution_jobs"]) == 1
    run(check())


def test_demo_offline_profile_remains_unsigned(monkeypatch):
    monkeypatch.delenv("CIPHERMESH_PROFILE", raising=False)
    monkeypatch.delenv("APPROVAL_SIGNATURE_MODE", raising=False)
    assert load_settings("demo-offline", environ={}).approval_signature_mode == "DISABLED"
    assert load_settings("demo-signed", environ={}).approval_signature_mode == "EIP712_V1"


def test_cli_accepts_public_binding_but_never_private_key_argument():
    from src.cli import build_parser

    parsed = build_parser().parse_args([
        "--profile", "demo-signed", "approval-key-bind",
        "--approver-id", "approver-a",
        "--signer-address", "0x1111111111111111111111111111111111111111",
        "--key-version", "1",
    ])
    assert parsed.signer_address.endswith("1111")
    with pytest.raises(SystemExit):
        build_parser().parse_args([
            "--profile", "demo-signed", "approval-sign-and-submit",
            "--approval-id", "approval-1", "--decision", "approve",
            "--key-env", "APPROVER_KEY", "--operator-id", "approver-a",
            "--private-key", "forbidden",
        ])
