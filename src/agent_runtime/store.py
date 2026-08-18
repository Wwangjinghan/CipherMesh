from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import (
    BigInteger, CheckConstraint, Integer, LargeBinary, String, Text,
    UniqueConstraint, select, update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from src.agent_protocol.common import content_digest, utc_now
from src.agent_protocol.constraints import ConstraintCapsule
from src.agent_protocol.errors import ProtocolError
from src.crypto_governance.approval import (
    canonical_intent_from_approval, signing_package, typed_data_from_approval,
)
from src.crypto_governance.commitments import intent_commitment
from src.crypto_governance.signatures import (
    recover_approval_signer, signature_digest,
)
from src.layer2_cow.db import Base, get_session

from .models import (
    ApprovalDecision, ApprovalRequest, ApprovalStatus, ApproverKeyBinding,
    KeyBindingStatus, OperatorAuthorizer, RuntimeEvent, SignatureMode,
)
from .state import CipherMeshState, TaskStatus


def _ms(value: datetime | None = None) -> int:
    return int((value or utc_now()).timestamp() * 1000)


def _dt(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, timezone.utc)


class AgentTaskRow(Base):
    __tablename__ = "agent_tasks"
    task_id: Mapped[str] = mapped_column(String, primary_key=True)
    trace_id: Mapped[str] = mapped_column(String, unique=True, index=True)
    thread_id: Mapped[str] = mapped_column(String, unique=True)
    state_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, index=True)
    max_steps: Mapped[int] = mapped_column(Integer)
    used_steps: Mapped[int] = mapped_column(Integer, default=0)
    max_tool_calls: Mapped[int] = mapped_column(Integer)
    used_tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    token_budget: Mapped[int] = mapped_column(Integer)
    used_tokens: Mapped[int] = mapped_column(Integer, default=0)
    max_replans: Mapped[int] = mapped_column(Integer)
    used_replans: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=0)
    deadline: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[int] = mapped_column(BigInteger)


class AgentEventRow(Base):
    __tablename__ = "agent_events"
    __table_args__ = (
        UniqueConstraint("task_id", "sequence", name="uq_agent_event_sequence"),
        UniqueConstraint("task_id", "dedupe_key", name="uq_agent_event_dedupe"),
    )
    event_id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(String, index=True)
    trace_id: Mapped[str] = mapped_column(String, index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String)
    reason_code: Mapped[str | None] = mapped_column(String, nullable=True)
    node_name: Mapped[str | None] = mapped_column(String, nullable=True)
    artifact_ids_json: Mapped[str] = mapped_column(Text)
    dedupe_key: Mapped[str] = mapped_column(String)
    created_at: Mapped[int] = mapped_column(BigInteger)


class ApprovalRequestRow(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        UniqueConstraint(
            "signature_domain", "expected_signer_address", "authorization_nonce",
            name="uq_approval_authorization_nonce",
        ),
        UniqueConstraint(
            "signature_domain", "verified_signer_address", "authorization_nonce",
            name="uq_approval_consumed_nonce",
        ),
        CheckConstraint(
            "signature_mode = 'DISABLED' OR ("
            "signature_mode = 'EIP712_V1' AND canonical_intent_version IS NOT NULL "
            "AND intent_commitment_scheme IS NOT NULL AND intent_commitment IS NOT NULL "
            "AND commitment_salt IS NOT NULL AND signature_domain IS NOT NULL "
            "AND authorization_nonce IS NOT NULL AND signature_deadline IS NOT NULL "
            "AND signature_scheme IS NOT NULL AND expected_signer_address IS NOT NULL "
            "AND expected_key_version IS NOT NULL)",
            name="ck_approval_signed_fields",
        ),
    )
    approval_request_id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(String, index=True)
    trace_id: Mapped[str] = mapped_column(String, index=True)
    thread_id: Mapped[str] = mapped_column(String)
    proposed_intent_artifact_id: Mapped[str] = mapped_column(String)
    signal_artifact_id: Mapped[str] = mapped_column(String)
    risk_artifact_id: Mapped[str] = mapped_column(String)
    constraint_capsule_id: Mapped[str] = mapped_column(String)
    approval_digest: Mapped[str] = mapped_column(String)
    requested_by: Mapped[str] = mapped_column(String)
    originating_principal_id: Mapped[str | None] = mapped_column(String, nullable=True)
    required_approver_id: Mapped[str | None] = mapped_column(String, nullable=True)
    intent_id: Mapped[str | None] = mapped_column(String, nullable=True)
    symbol: Mapped[str | None] = mapped_column(String, nullable=True)
    side: Mapped[str | None] = mapped_column(String, nullable=True)
    quantity: Mapped[str | None] = mapped_column(String, nullable=True)
    limit_price: Mapped[str | None] = mapped_column(String, nullable=True)
    binding_schema_version: Mapped[str | None] = mapped_column(String, nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String, nullable=True)
    intent_version: Mapped[str | None] = mapped_column(String, nullable=True)
    policy_version: Mapped[str | None] = mapped_column(String, nullable=True)
    constraint_digest: Mapped[str | None] = mapped_column(String, nullable=True)
    signature_mode: Mapped[str] = mapped_column(String, nullable=False, default="DISABLED")
    canonical_intent_version: Mapped[str | None] = mapped_column(String, nullable=True)
    intent_commitment_scheme: Mapped[str | None] = mapped_column(String, nullable=True)
    intent_commitment: Mapped[str | None] = mapped_column(String, nullable=True)
    commitment_salt: Mapped[str | None] = mapped_column(String, nullable=True)
    signature_domain: Mapped[str | None] = mapped_column(Text, nullable=True)
    authorization_nonce: Mapped[str | None] = mapped_column(String, nullable=True)
    signature_deadline: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    signature_scheme: Mapped[str | None] = mapped_column(String, nullable=True)
    expected_signer_address: Mapped[str | None] = mapped_column(String, nullable=True)
    expected_key_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    verified_signer_address: Mapped[str | None] = mapped_column(String, nullable=True)
    signature_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    signature_digest: Mapped[str | None] = mapped_column(String, nullable=True)
    signature_verified_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    nonce_consumed_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String)
    version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[int] = mapped_column(BigInteger)
    resolved_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String, nullable=True)
    resolution_reason_code: Mapped[str | None] = mapped_column(String, nullable=True)


class ApprovalEventRow(Base):
    __tablename__ = "approval_events"
    event_id: Mapped[str] = mapped_column(String, primary_key=True)
    approval_request_id: Mapped[str] = mapped_column(String, index=True)
    task_id: Mapped[str] = mapped_column(String, index=True)
    version: Mapped[int] = mapped_column(Integer)
    operator_id: Mapped[str] = mapped_column(String)
    decision: Mapped[str] = mapped_column(String)
    reason_code: Mapped[str] = mapped_column(String)
    created_at: Mapped[int] = mapped_column(BigInteger)


class ApproverKeyBindingRow(Base):
    __tablename__ = "approver_key_bindings"
    __table_args__ = (
        UniqueConstraint(
            "approver_id", "deployment_domain", "environment", "key_version",
            name="uq_approver_key_version",
        ),
        UniqueConstraint(
            "approver_id", "deployment_domain", "environment", "active_slot",
            name="uq_approver_active_key",
        ),
    )

    binding_id: Mapped[str] = mapped_column(String, primary_key=True)
    approver_id: Mapped[str] = mapped_column(String, index=True)
    signature_scheme: Mapped[str] = mapped_column(String)
    signer_address: Mapped[str] = mapped_column(String)
    key_version: Mapped[int] = mapped_column(Integer)
    deployment_domain: Mapped[str] = mapped_column(String)
    environment: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    active_slot: Mapped[str | None] = mapped_column(String, nullable=True)
    valid_from: Mapped[int] = mapped_column(BigInteger)
    valid_until: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[int] = mapped_column(BigInteger)
    revoked_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class RuntimeCheckpointRow(Base):
    __tablename__ = "agent_checkpoints"
    checkpoint_id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(String, index=True)
    thread_id: Mapped[str] = mapped_column(String, index=True)
    node_name: Mapped[str] = mapped_column(String)
    state_schema_version: Mapped[str] = mapped_column(String)
    state_json: Mapped[str] = mapped_column(Text)
    state_digest: Mapped[str] = mapped_column(String)
    created_at: Mapped[int] = mapped_column(BigInteger)


class NodeJournalRow(Base):
    __tablename__ = "node_execution_journal"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "node_name", "input_digest", "node_version",
            name="uq_node_execution_input",
        ),
    )
    journal_id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(String, index=True)
    node_name: Mapped[str] = mapped_column(String)
    input_digest: Mapped[str] = mapped_column(String)
    node_version: Mapped[str] = mapped_column(String)
    attempt: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String)
    output_artifact_ids_json: Mapped[str] = mapped_column(Text)
    output_state_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[int] = mapped_column(BigInteger)
    completed_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String, nullable=True)


class PrivateProofMaterialRow(Base):
    __tablename__ = "private_proof_material"
    task_id: Mapped[str] = mapped_column(String, primary_key=True)
    order_id: Mapped[str] = mapped_column(String, unique=True)
    proof_digest: Mapped[str] = mapped_column(String)
    order_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(BigInteger)


class ConstraintCapsuleRow(Base):
    __tablename__ = "constraint_capsules"
    capsule_id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(String, index=True)
    constraint_digest: Mapped[str] = mapped_column(String)
    capsule_json: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[int] = mapped_column(BigInteger)


class LangGraphCheckpointRow(Base):
    __tablename__ = "langgraph_checkpoints"
    __table_args__ = (
        UniqueConstraint(
            "thread_id", "checkpoint_ns", "checkpoint_id",
            name="uq_langgraph_checkpoint",
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    thread_id: Mapped[str] = mapped_column(String, index=True)
    checkpoint_ns: Mapped[str] = mapped_column(String)
    checkpoint_id: Mapped[str] = mapped_column(String)
    parent_checkpoint_id: Mapped[str | None] = mapped_column(String, nullable=True)
    checkpoint_type: Mapped[str] = mapped_column(String)
    checkpoint_blob: Mapped[bytes] = mapped_column(LargeBinary)
    metadata_type: Mapped[str] = mapped_column(String)
    metadata_blob: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[int] = mapped_column(BigInteger)


class LangGraphWriteRow(Base):
    __tablename__ = "langgraph_checkpoint_writes"
    __table_args__ = (
        UniqueConstraint(
            "thread_id", "checkpoint_ns", "checkpoint_id", "task_id",
            "write_index", name="uq_langgraph_write",
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    thread_id: Mapped[str] = mapped_column(String, index=True)
    checkpoint_ns: Mapped[str] = mapped_column(String)
    checkpoint_id: Mapped[str] = mapped_column(String)
    task_id: Mapped[str] = mapped_column(String)
    task_path: Mapped[str] = mapped_column(String)
    write_index: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String)
    value_type: Mapped[str] = mapped_column(String)
    value_blob: Mapped[bytes] = mapped_column(LargeBinary)


class RuntimeStore:
    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or utc_now

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("runtime clock must return a timezone-aware datetime")
        return value

    async def list_tasks(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return safe task summaries for operator dashboards."""
        async with get_session() as session:
            rows = (
                await session.execute(
                    select(AgentTaskRow)
                    .order_by(AgentTaskRow.updated_at.desc())
                    .limit(max(1, min(limit, 200)))
                )
            ).scalars().all()
        return [
            {
                "task_id": row.task_id,
                "trace_id": row.trace_id,
                "status": row.status,
                "used_steps": row.used_steps,
                "max_steps": row.max_steps,
                "used_tool_calls": row.used_tool_calls,
                "max_tool_calls": row.max_tool_calls,
                "used_replans": row.used_replans,
                "max_replans": row.max_replans,
                "created_at": row.created_at,
                "updated_at": row.updated_at,
            }
            for row in rows
        ]

    async def create_task(self, state: CipherMeshState) -> None:
        spec = state.task_spec_snapshot
        async with get_session() as session:
            async with session.begin():
                session.add(AgentTaskRow(
                    task_id=state.task_id, trace_id=state.trace_id,
                    thread_id=state.thread_id, state_json=state.model_dump_json(),
                    status=state.current_status.value,
                    max_steps=int(spec["max_steps"]), max_tool_calls=int(spec["tool_budget"]),
                    token_budget=int(spec["token_budget"]),
                    max_replans=int(spec.get("max_replans", 2)),
                    deadline=_ms(state.deadline), created_at=_ms(state.created_at),
                    updated_at=_ms(state.updated_at),
                ))
        await self.append_event(state, "TASK_CREATED", dedupe_key="TASK_CREATED")

    async def load_state(self, task_id: str) -> CipherMeshState:
        async with get_session() as session:
            row = await session.get(AgentTaskRow, task_id)
        if row is None:
            raise ProtocolError("TASK_NOT_FOUND", task_id)
        return CipherMeshState.model_validate_json(row.state_json)

    async def save_state(self, state: CipherMeshState) -> None:
        state.updated_at = utc_now()
        async with get_session() as session:
            async with session.begin():
                row = await session.get(AgentTaskRow, state.task_id)
                if row is None:
                    raise ProtocolError("TASK_NOT_FOUND", state.task_id)
                state.step_count = row.used_steps
                state.tool_budget_used = row.used_tool_calls
                state.token_budget_used = row.used_tokens
                state.replan_count = row.used_replans
                row.state_json = state.model_dump_json()
                row.status = state.current_status.value
                row.updated_at = _ms(state.updated_at)
                row.version += 1

    async def reserve_budget(
        self, task_id: str, *, steps: int = 0, tools: int = 0,
        tokens: int = 0, replans: int = 0,
    ) -> None:
        async with get_session() as session:
            async with session.begin():
                result = await session.execute(
                    update(AgentTaskRow).where(
                        AgentTaskRow.task_id == task_id,
                        AgentTaskRow.used_steps + steps <= AgentTaskRow.max_steps,
                        AgentTaskRow.used_tool_calls + tools <= AgentTaskRow.max_tool_calls,
                        AgentTaskRow.used_tokens + tokens <= AgentTaskRow.token_budget,
                        AgentTaskRow.used_replans + replans <= AgentTaskRow.max_replans,
                        AgentTaskRow.deadline > _ms(),
                    ).values(
                        used_steps=AgentTaskRow.used_steps + steps,
                        used_tool_calls=AgentTaskRow.used_tool_calls + tools,
                        used_tokens=AgentTaskRow.used_tokens + tokens,
                        used_replans=AgentTaskRow.used_replans + replans,
                        version=AgentTaskRow.version + 1, updated_at=_ms(),
                    )
                )
                if result.rowcount != 1:
                    row = await session.get(AgentTaskRow, task_id)
                    if row is None:
                        raise ProtocolError("TASK_NOT_FOUND", task_id)
                    if row.deadline <= _ms():
                        raise ProtocolError("TASK_EXPIRED", task_id)
                    if row.used_steps + steps > row.max_steps:
                        raise ProtocolError("STEP_LIMIT_REACHED", task_id)
                    if row.used_replans + replans > row.max_replans:
                        raise ProtocolError("REPLAN_LIMIT_REACHED", task_id)
                    raise ProtocolError("BUDGET_EXHAUSTED", task_id)

    async def append_event(
        self, state: CipherMeshState, event_type: str, *,
        reason_code: str | None = None, artifact_ids: list[str] | None = None,
        node_name: str | None = None, dedupe_key: str | None = None,
    ) -> RuntimeEvent:
        key = dedupe_key or f"{event_type}:{uuid.uuid4()}"
        async with get_session() as session:
            async with session.begin():
                existing = (await session.execute(select(AgentEventRow).where(
                    AgentEventRow.task_id == state.task_id,
                    AgentEventRow.dedupe_key == key,
                ))).scalar_one_or_none()
                if existing is not None:
                    return self._event(existing)
                task = await session.get(AgentTaskRow, state.task_id)
                if task is None:
                    raise ProtocolError("TASK_NOT_FOUND", state.task_id)
                sequence = (await session.execute(select(AgentEventRow.sequence).where(
                    AgentEventRow.task_id == state.task_id
                ).order_by(AgentEventRow.sequence.desc()).limit(1))).scalar_one_or_none()
                row = AgentEventRow(
                    event_id=str(uuid.uuid4()), task_id=state.task_id,
                    trace_id=state.trace_id, sequence=(sequence or 0) + 1,
                    event_type=event_type, reason_code=reason_code,
                    node_name=node_name,
                    artifact_ids_json=json.dumps(artifact_ids or []),
                    dedupe_key=key, created_at=_ms(),
                )
                session.add(row)
                state.event_sequence = row.sequence
            return self._event(row)

    @staticmethod
    def _event(row: AgentEventRow) -> RuntimeEvent:
        return RuntimeEvent(
            task_id=row.task_id, trace_id=row.trace_id, sequence=row.sequence,
            event_type=row.event_type, reason_code=row.reason_code,
            artifact_ids=json.loads(row.artifact_ids_json),
            node_name=row.node_name, created_at=_dt(row.created_at),
        )

    async def events(self, task_id: str) -> list[RuntimeEvent]:
        async with get_session() as session:
            rows = (await session.execute(select(AgentEventRow).where(
                AgentEventRow.task_id == task_id
            ).order_by(AgentEventRow.sequence))).scalars().all()
        return [self._event(row) for row in rows]

    async def checkpoint(self, state: CipherMeshState, node_name: str) -> str:
        raw = state.model_dump(mode="json")
        checkpoint_id = str(uuid.uuid4())
        async with get_session() as session:
            async with session.begin():
                session.add(RuntimeCheckpointRow(
                    checkpoint_id=checkpoint_id, task_id=state.task_id,
                    thread_id=state.thread_id, node_name=node_name,
                    state_schema_version=state.state_schema_version,
                    state_json=json.dumps(raw, sort_keys=True),
                    state_digest=content_digest(raw), created_at=_ms(),
                ))
        await self.append_event(
            state, "CHECKPOINT_SAVED", node_name=node_name,
            dedupe_key=f"CHECKPOINT_SAVED:{checkpoint_id}",
        )
        return checkpoint_id

    async def latest_checkpoint(self, task_id: str) -> CipherMeshState:
        async with get_session() as session:
            row = (await session.execute(select(RuntimeCheckpointRow).where(
                RuntimeCheckpointRow.task_id == task_id
            ).order_by(RuntimeCheckpointRow.created_at.desc()).limit(1))).scalar_one_or_none()
        if row is None:
            raise ProtocolError("CHECKPOINT_NOT_FOUND", task_id)
        raw = json.loads(row.state_json)
        if content_digest(raw) != row.state_digest:
            raise ProtocolError("CHECKPOINT_TAMPERED", task_id)
        return CipherMeshState.model_validate(raw)

    async def start_journal(
        self, task_id: str, node_name: str, input_values: Any,
        node_version: str = "1.0",
    ) -> tuple[NodeJournalRow, bool]:
        digest = content_digest(input_values)
        async with get_session() as session:
            async with session.begin():
                row = (await session.execute(select(NodeJournalRow).where(
                    NodeJournalRow.task_id == task_id,
                    NodeJournalRow.node_name == node_name,
                    NodeJournalRow.input_digest == digest,
                    NodeJournalRow.node_version == node_version,
                ))).scalar_one_or_none()
                if row is not None:
                    return row, row.status == "COMPLETED"
                row = NodeJournalRow(
                    journal_id=str(uuid.uuid4()), task_id=task_id,
                    node_name=node_name, input_digest=digest,
                    node_version=node_version, attempt=1, status="RUNNING",
                    output_artifact_ids_json="[]", started_at=_ms(),
                )
                session.add(row)
            return row, False

    async def complete_journal(
        self, journal_id: str, state: CipherMeshState,
        output_artifact_ids: list[str] | None = None,
    ) -> None:
        async with get_session() as session:
            async with session.begin():
                row = await session.get(NodeJournalRow, journal_id)
                if row is None:
                    raise ProtocolError("JOURNAL_NOT_FOUND", journal_id)
                row.status = "COMPLETED"
                row.output_artifact_ids_json = json.dumps(output_artifact_ids or [])
                row.output_state_json = state.model_dump_json()
                row.completed_at = _ms()

    async def bind_approver_key(
        self, binding: ApproverKeyBinding,
    ) -> ApproverKeyBinding:
        """Register one public signer binding; private key material is forbidden."""
        from eth_utils import to_checksum_address

        normalized = binding.model_copy(
            update={"signer_address": to_checksum_address(binding.signer_address)}
        )
        try:
            async with get_session() as session:
                async with session.begin():
                    active = (await session.execute(select(ApproverKeyBindingRow).where(
                        ApproverKeyBindingRow.approver_id == normalized.approver_id,
                        ApproverKeyBindingRow.deployment_domain == normalized.deployment_domain,
                        ApproverKeyBindingRow.environment == normalized.environment,
                        ApproverKeyBindingRow.status == KeyBindingStatus.ACTIVE.value,
                    ))).scalar_one_or_none()
                    if active is not None:
                        if (
                            active.key_version == normalized.key_version
                            and active.signer_address == normalized.signer_address
                        ):
                            return self._key_binding(active)
                        raise ProtocolError(
                            "KEY_BINDING_CONFLICT",
                            "an active key binding already exists for this approver and environment",
                        )
                    session.add(self._key_binding_row(normalized))
        except IntegrityError as exc:
            raise ProtocolError(
                "KEY_BINDING_CONFLICT", "concurrent key binding registration conflicted"
            ) from exc
        return normalized

    async def revoke_approver_key(
        self, *, approver_id: str, deployment_domain: str,
        environment: str, key_version: int,
    ) -> ApproverKeyBinding:
        async with get_session() as session:
            async with session.begin():
                row = (await session.execute(select(ApproverKeyBindingRow).where(
                    ApproverKeyBindingRow.approver_id == approver_id,
                    ApproverKeyBindingRow.deployment_domain == deployment_domain,
                    ApproverKeyBindingRow.environment == environment,
                    ApproverKeyBindingRow.key_version == key_version,
                ))).scalar_one_or_none()
                if row is None:
                    raise ProtocolError("KEY_BINDING_NOT_FOUND", approver_id)
                if row.status != KeyBindingStatus.REVOKED.value:
                    row.status = KeyBindingStatus.REVOKED.value
                    row.active_slot = None
                    row.revoked_at = _ms()
        return self._key_binding(row)

    async def active_approver_key(
        self, *, approver_id: str, deployment_domain: str, environment: str,
    ) -> ApproverKeyBinding:
        now_ms = _ms(self._now())
        async with get_session() as session:
            rows = (await session.execute(select(ApproverKeyBindingRow).where(
                ApproverKeyBindingRow.approver_id == approver_id,
                ApproverKeyBindingRow.deployment_domain == deployment_domain,
                ApproverKeyBindingRow.environment == environment,
                ApproverKeyBindingRow.status == KeyBindingStatus.ACTIVE.value,
                ApproverKeyBindingRow.valid_from <= now_ms,
            ))).scalars().all()
        current = [row for row in rows if row.valid_until is None or row.valid_until > now_ms]
        if len(current) != 1:
            code = "KEY_BINDING_NOT_FOUND" if not current else "KEY_BINDING_CONFLICT"
            raise ProtocolError(code, "exactly one active approver key is required")
        return self._key_binding(current[0])

    async def get_approval_by_id(self, approval_request_id: str) -> ApprovalRequest:
        async with get_session() as session:
            row = await session.get(ApprovalRequestRow, approval_request_id)
        if row is None:
            raise ProtocolError("APPROVAL_NOT_FOUND", approval_request_id)
        await self._expire_pending_approval(row.task_id, approval_request_id)
        async with get_session() as session:
            row = await session.get(ApprovalRequestRow, approval_request_id)
        return self._approval(row)

    async def approval_signing_package(
        self, approval_request_id: str, operator_id: str,
        authorizer: OperatorAuthorizer,
    ) -> dict[str, Any]:
        authorizer.authorize(operator_id)
        request = await self.get_approval_by_id(approval_request_id)
        if request.required_approver_id != operator_id:
            raise ProtocolError(
                "APPROVAL_PRINCIPAL_MISMATCH",
                "operator is not authorised for this approval request",
            )
        if request.signature_mode != SignatureMode.EIP712_V1:
            raise ProtocolError("SIGNATURE_MODE_DISABLED", approval_request_id)
        if request.status != ApprovalStatus.PENDING:
            raise ProtocolError("APPROVAL_CONFLICT", request.status.value)
        try:
            return signing_package(request)
        except ValueError as exc:
            raise ProtocolError("COMMITMENT_MISMATCH", str(exc)) from exc

    async def verify_signed_approval_evidence(
        self, approval_request_id: str,
    ) -> ApprovalRequest:
        """Revalidate persisted signed evidence without any private-key action."""
        request = await self.get_approval_by_id(approval_request_id)
        if request.signature_mode != SignatureMode.EIP712_V1:
            raise ProtocolError("SIGNATURE_REQUIRED", "batch requires signed approval")
        if request.status != ApprovalStatus.APPROVED:
            raise ProtocolError("APPROVAL_REQUIRED", request.status.value)
        now_ms = _ms(self._now())
        if _ms(request.expires_at) <= now_ms:
            raise ProtocolError("APPROVAL_EXPIRED", approval_request_id)
        if not all([
            request.verified_signer_address,
            request.signature_digest,
            request.signature_verified_at,
            request.nonce_consumed_at,
            request.authorization_nonce,
        ]):
            raise ProtocolError("SIGNATURE_INVALID", "signed approval evidence is incomplete")
        try:
            canonical = canonical_intent_from_approval(request)
            recomputed = intent_commitment(canonical, request.commitment_salt or "")
        except ValueError as exc:
            raise ProtocolError("COMMITMENT_MISMATCH", str(exc)) from exc
        if recomputed != request.intent_commitment:
            raise ProtocolError("COMMITMENT_MISMATCH", approval_request_id)

        domain = json.loads(request.signature_domain or "{}")
        async with get_session() as session:
            binding = (await session.execute(select(ApproverKeyBindingRow).where(
                ApproverKeyBindingRow.approver_id == request.required_approver_id,
                ApproverKeyBindingRow.key_version == request.expected_key_version,
                ApproverKeyBindingRow.signer_address == request.verified_signer_address,
                ApproverKeyBindingRow.deployment_domain == domain.get("deploymentDomain"),
                ApproverKeyBindingRow.environment == domain.get("environment"),
            ))).scalar_one_or_none()
            duplicate = (await session.execute(select(ApprovalRequestRow).where(
                ApprovalRequestRow.approval_request_id != approval_request_id,
                ApprovalRequestRow.signature_domain == request.signature_domain,
                ApprovalRequestRow.authorization_nonce == request.authorization_nonce,
                ApprovalRequestRow.nonce_consumed_at.is_not(None),
            ))).scalar_one_or_none()
            row = await session.get(ApprovalRequestRow, approval_request_id)
        if binding is None:
            raise ProtocolError("KEY_BINDING_NOT_FOUND", request.required_approver_id)
        if binding.status != KeyBindingStatus.ACTIVE.value:
            raise ProtocolError("KEY_REVOKED", request.required_approver_id)
        if binding.valid_from > now_ms or (
            binding.valid_until is not None and binding.valid_until <= now_ms
        ):
            raise ProtocolError("KEY_REVOKED", "key binding is outside its validity window")
        if duplicate is not None:
            raise ProtocolError("NONCE_ALREADY_USED", request.authorization_nonce or "")
        try:
            recovered = recover_approval_signer(
                typed_data_from_approval(request, ApprovalStatus.APPROVED.value),
                row.signature_value or "",
            )
            persisted_digest = signature_digest(row.signature_value or "")
        except ValueError as exc:
            raise ProtocolError("SIGNATURE_INVALID", str(exc)) from exc
        if (
            recovered != request.verified_signer_address
            or recovered != request.expected_signer_address
            or persisted_digest != request.signature_digest
        ):
            raise ProtocolError("SIGNER_MISMATCH", "persisted signature evidence no longer matches")
        return request

    async def create_approval(
        self, request: ApprovalRequest, state: CipherMeshState,
    ) -> ApprovalRequest:
        try:
            async with get_session() as session:
                async with session.begin():
                    pending = (await session.execute(select(ApprovalRequestRow).where(
                        ApprovalRequestRow.task_id == request.task_id,
                        ApprovalRequestRow.status == ApprovalStatus.PENDING.value,
                    ))).scalar_one_or_none()
                    if pending is not None:
                        if pending.approval_digest == request.approval_digest:
                            return self._approval(pending)
                        pending.status = ApprovalStatus.SUPERSEDED.value
                        pending.resolved_at = _ms()
                        pending.resolution_reason_code = "PLAN_CHANGED"
                    if request.signature_mode == SignatureMode.EIP712_V1:
                        duplicate_nonce = (await session.execute(select(ApprovalRequestRow).where(
                            ApprovalRequestRow.signature_domain == request.signature_domain,
                            ApprovalRequestRow.expected_signer_address == request.expected_signer_address,
                            ApprovalRequestRow.authorization_nonce == request.authorization_nonce,
                        ))).scalar_one_or_none()
                        if duplicate_nonce is not None:
                            raise ProtocolError(
                                "NONCE_ALREADY_USED", "authorization nonce is already allocated"
                            )
                    session.add(self._approval_row(request))
        except IntegrityError as exc:
            raise ProtocolError(
                "NONCE_ALREADY_USED", "authorization nonce allocation conflicted"
            ) from exc
        await self.append_event(
            state, "APPROVAL_REQUESTED",
            artifact_ids=[request.proposed_intent_artifact_id],
            dedupe_key=f"APPROVAL_REQUESTED:{request.approval_request_id}",
        )
        return request

    async def _expire_pending_approval(
        self,
        task_id: str,
        approval_request_id: str | None = None,
    ) -> None:
        """Atomically expire one due request and emit its event at most once."""
        now = self._now()
        now_ms = _ms(now)
        async with get_session() as session:
            async with session.begin():
                query = select(ApprovalRequestRow).where(
                    ApprovalRequestRow.task_id == task_id
                )
                if approval_request_id is not None:
                    query = query.where(
                        ApprovalRequestRow.approval_request_id
                        == approval_request_id
                    )
                row = (
                    await session.execute(
                        query.order_by(ApprovalRequestRow.created_at.desc()).limit(1)
                    )
                ).scalar_one_or_none()
                if (
                    row is None
                    or row.status != ApprovalStatus.PENDING.value
                    or row.expires_at > now_ms
                ):
                    return
                result = await session.execute(
                    update(ApprovalRequestRow).where(
                        ApprovalRequestRow.approval_request_id
                        == row.approval_request_id,
                        ApprovalRequestRow.status == ApprovalStatus.PENDING.value,
                        ApprovalRequestRow.expires_at <= now_ms,
                    ).values(
                        status=ApprovalStatus.EXPIRED.value,
                        version=ApprovalRequestRow.version + 1,
                        resolved_at=now_ms,
                        resolved_by=None,
                        resolution_reason_code="APPROVAL_EXPIRED",
                    )
                )
                if result.rowcount != 1:
                    return

                task = await session.get(AgentTaskRow, task_id)
                if task is None:
                    raise ProtocolError("TASK_NOT_FOUND", task_id)
                state = CipherMeshState.model_validate_json(task.state_json)
                is_current_request = (
                    state.approval_request_id == row.approval_request_id
                )
                if is_current_request:
                    state.approval_status = ApprovalStatus.EXPIRED.value
                    if state.current_status == TaskStatus.WAITING_APPROVAL:
                        state.current_status = TaskStatus.EXPIRED
                    state.updated_at = now

                dedupe_key = f"APPROVAL_EXPIRED:{row.approval_request_id}"
                existing = (
                    await session.execute(
                        select(AgentEventRow).where(
                            AgentEventRow.task_id == task_id,
                            AgentEventRow.dedupe_key == dedupe_key,
                        )
                    )
                ).scalar_one_or_none()
                if existing is None:
                    sequence = (
                        await session.execute(
                            select(AgentEventRow.sequence)
                            .where(AgentEventRow.task_id == task_id)
                            .order_by(AgentEventRow.sequence.desc())
                            .limit(1)
                        )
                    ).scalar_one_or_none()
                    event = AgentEventRow(
                        event_id=str(uuid.uuid4()),
                        task_id=task_id,
                        trace_id=row.trace_id,
                        sequence=(sequence or 0) + 1,
                        event_type="APPROVAL_EXPIRED",
                        reason_code="APPROVAL_EXPIRED",
                        node_name=None,
                        artifact_ids_json="[]",
                        dedupe_key=dedupe_key,
                        created_at=now_ms,
                    )
                    session.add(event)
                    if is_current_request:
                        state.event_sequence = event.sequence
                if is_current_request:
                    task.state_json = state.model_dump_json()
                    task.status = state.current_status.value
                    task.updated_at = now_ms
                    task.version += 1

    async def get_approval(self, task_id: str) -> ApprovalRequest:
        await self._expire_pending_approval(task_id)
        async with get_session() as session:
            row = (await session.execute(select(ApprovalRequestRow).where(
                ApprovalRequestRow.task_id == task_id
            ).order_by(ApprovalRequestRow.created_at.desc()).limit(1))).scalar_one_or_none()
        if row is None:
            raise ProtocolError("APPROVAL_NOT_FOUND", task_id)
        return self._approval(row)

    async def resolve_approval(
        self, task_id: str, decision: ApprovalDecision,
        authorizer: OperatorAuthorizer,
    ) -> tuple[ApprovalRequest, bool]:
        authorizer.authorize(decision.operator_id)
        if decision.decision not in {ApprovalStatus.APPROVED, ApprovalStatus.REJECTED}:
            raise ProtocolError("APPROVAL_DECISION_INVALID", decision.decision.value)
        await self._expire_pending_approval(
            task_id, decision.approval_request_id
        )
        try:
            async with get_session() as session:
                async with session.begin():
                    row = await session.get(
                        ApprovalRequestRow, decision.approval_request_id
                    )
                    if row is None or row.task_id != task_id:
                        raise ProtocolError("APPROVAL_NOT_FOUND", decision.approval_request_id)
                    if (
                        row.required_approver_id is not None
                        and row.required_approver_id != decision.operator_id
                    ):
                        raise ProtocolError(
                            "APPROVAL_PRINCIPAL_MISMATCH",
                            "operator is not authorised for this approval request",
                        )
                    if row.status == ApprovalStatus.EXPIRED.value:
                        raise ProtocolError("APPROVAL_EXPIRED", row.approval_request_id)

                    signed = row.signature_mode == SignatureMode.EIP712_V1.value
                    supplied_digest: str | None = None
                    recovered: str | None = None
                    now_ms = _ms(self._now())
                    if signed:
                        envelope = decision.signature_envelope
                        if envelope is None:
                            raise ProtocolError("SIGNATURE_REQUIRED", "signed approval requires EIP-712")
                        if envelope.key_version != row.expected_key_version:
                            raise ProtocolError("KEY_VERSION_MISMATCH", "approval is bound to another key version")
                        try:
                            supplied_digest = signature_digest(envelope.signature)
                        except ValueError as exc:
                            raise ProtocolError("SIGNATURE_MALFORMED", str(exc)) from exc

                        if row.status != ApprovalStatus.PENDING.value:
                            if (
                                row.status == decision.decision.value
                                and row.resolved_by == decision.operator_id
                                and row.signature_digest == supplied_digest
                            ):
                                return self._approval(row), True
                            raise ProtocolError("APPROVAL_CONFLICT", row.status)
                        if row.signature_deadline is None or now_ms >= row.signature_deadline:
                            raise ProtocolError("SIGNATURE_EXPIRED", row.approval_request_id)

                        request = self._approval(row)
                        try:
                            canonical = canonical_intent_from_approval(request)
                            recomputed = intent_commitment(
                                canonical, request.commitment_salt or ""
                            )
                        except ValueError as exc:
                            raise ProtocolError("COMMITMENT_MISMATCH", str(exc)) from exc
                        if recomputed != row.intent_commitment:
                            raise ProtocolError("COMMITMENT_MISMATCH", row.approval_request_id)

                        domain = json.loads(row.signature_domain or "{}")
                        binding = (await session.execute(select(ApproverKeyBindingRow).where(
                            ApproverKeyBindingRow.approver_id == row.required_approver_id,
                            ApproverKeyBindingRow.key_version == row.expected_key_version,
                            ApproverKeyBindingRow.signer_address == row.expected_signer_address,
                            ApproverKeyBindingRow.deployment_domain == domain.get("deploymentDomain"),
                            ApproverKeyBindingRow.environment == domain.get("environment"),
                        ))).scalar_one_or_none()
                        if binding is None:
                            raise ProtocolError("KEY_BINDING_NOT_FOUND", row.required_approver_id or "")
                        if binding.status != KeyBindingStatus.ACTIVE.value:
                            raise ProtocolError("KEY_REVOKED", row.required_approver_id or "")
                        if binding.valid_from > now_ms or (
                            binding.valid_until is not None and binding.valid_until <= now_ms
                        ):
                            raise ProtocolError("KEY_REVOKED", "key binding is outside its validity window")
                        try:
                            typed_data = typed_data_from_approval(request, decision.decision.value)
                            recovered = recover_approval_signer(
                                typed_data, envelope.signature
                            )
                        except ValueError as exc:
                            raise ProtocolError("SIGNATURE_INVALID", str(exc)) from exc
                        if recovered != row.expected_signer_address:
                            raise ProtocolError("SIGNER_MISMATCH", "recovered signer is not the bound approver key")

                        other = (await session.execute(select(ApprovalRequestRow).where(
                            ApprovalRequestRow.approval_request_id != row.approval_request_id,
                            ApprovalRequestRow.signature_domain == row.signature_domain,
                            ApprovalRequestRow.authorization_nonce == row.authorization_nonce,
                            ApprovalRequestRow.expected_signer_address == recovered,
                            ApprovalRequestRow.nonce_consumed_at.is_not(None),
                        ))).scalar_one_or_none()
                        if other is not None:
                            raise ProtocolError("NONCE_ALREADY_USED", row.authorization_nonce or "")
                    elif row.status != ApprovalStatus.PENDING.value:
                        if row.status == decision.decision.value and row.resolved_by == decision.operator_id:
                            return self._approval(row), True
                        raise ProtocolError("APPROVAL_CONFLICT", row.status)

                    if row.version != decision.expected_version:
                        raise ProtocolError("APPROVAL_VERSION_CONFLICT", str(row.version))
                    values: dict[str, Any] = {
                        "status": decision.decision.value,
                        "version": decision.expected_version + 1,
                        "resolved_at": now_ms,
                        "resolved_by": decision.operator_id,
                        "resolution_reason_code": decision.reason_code,
                    }
                    if signed:
                        values.update({
                            "verified_signer_address": recovered,
                            "signature_value": decision.signature_envelope.signature,
                            "signature_digest": supplied_digest,
                            "signature_verified_at": now_ms,
                            "nonce_consumed_at": now_ms,
                        })
                    result = await session.execute(update(ApprovalRequestRow).where(
                        ApprovalRequestRow.approval_request_id == row.approval_request_id,
                        ApprovalRequestRow.version == decision.expected_version,
                        ApprovalRequestRow.status == ApprovalStatus.PENDING.value,
                        ApprovalRequestRow.nonce_consumed_at.is_(None) if signed else ApprovalRequestRow.status == ApprovalStatus.PENDING.value,
                    ).values(**values))
                    if result.rowcount != 1:
                        raise ProtocolError("APPROVAL_CONFLICT", row.approval_request_id)
                    session.add(ApprovalEventRow(
                        event_id=str(uuid.uuid4()),
                        approval_request_id=row.approval_request_id,
                        task_id=task_id, version=decision.expected_version + 1,
                        operator_id=decision.operator_id,
                        decision=decision.decision.value,
                        reason_code=decision.reason_code, created_at=now_ms,
                    ))
        except IntegrityError as exc:
            raise ProtocolError("NONCE_ALREADY_USED", "authorization nonce was already consumed") from exc
        return await self.get_approval(task_id), False

    @staticmethod
    def _approval_row(value: ApprovalRequest) -> ApprovalRequestRow:
        return ApprovalRequestRow(
            approval_request_id=value.approval_request_id, task_id=value.task_id,
            trace_id=value.trace_id, thread_id=value.thread_id,
            proposed_intent_artifact_id=value.proposed_intent_artifact_id,
            signal_artifact_id=value.signal_artifact_id,
            risk_artifact_id=value.risk_artifact_id,
            constraint_capsule_id=value.constraint_capsule_id,
            approval_digest=value.approval_digest,
            requested_by=value.requested_by,
            originating_principal_id=value.originating_principal_id,
            required_approver_id=value.required_approver_id,
            intent_id=value.intent_id, symbol=value.symbol, side=value.side,
            quantity=str(value.quantity), limit_price=str(value.limit_price),
            binding_schema_version=value.binding_schema_version,
            agent_id=value.agent_id, intent_version=value.intent_version,
            policy_version=value.policy_version,
            constraint_digest=value.constraint_digest,
            signature_mode=value.signature_mode.value,
            canonical_intent_version=value.canonical_intent_version,
            intent_commitment_scheme=value.intent_commitment_scheme,
            intent_commitment=value.intent_commitment,
            commitment_salt=value.commitment_salt,
            signature_domain=value.signature_domain,
            authorization_nonce=value.authorization_nonce,
            signature_deadline=(
                _ms(value.signature_deadline) if value.signature_deadline else None
            ),
            signature_scheme=value.signature_scheme,
            expected_signer_address=value.expected_signer_address,
            expected_key_version=value.expected_key_version,
            verified_signer_address=value.verified_signer_address,
            signature_digest=value.signature_digest,
            signature_verified_at=(
                _ms(value.signature_verified_at) if value.signature_verified_at else None
            ),
            nonce_consumed_at=(
                _ms(value.nonce_consumed_at) if value.nonce_consumed_at else None
            ),
            status=value.status.value,
            version=value.version, created_at=_ms(value.created_at),
            expires_at=_ms(value.expires_at), resolved_at=None,
            resolved_by=None, resolution_reason_code=None,
        )

    @staticmethod
    def _approval(row: ApprovalRequestRow) -> ApprovalRequest:
        return ApprovalRequest(
            approval_request_id=row.approval_request_id, task_id=row.task_id,
            trace_id=row.trace_id, thread_id=row.thread_id,
            proposed_intent_artifact_id=row.proposed_intent_artifact_id,
            signal_artifact_id=row.signal_artifact_id,
            risk_artifact_id=row.risk_artifact_id,
            constraint_capsule_id=row.constraint_capsule_id,
            approval_digest=row.approval_digest, requested_by=row.requested_by,
            originating_principal_id=row.originating_principal_id or "legacy-principal",
            required_approver_id=row.required_approver_id or "test-operator",
            intent_id=row.intent_id or row.proposed_intent_artifact_id,
            symbol=row.symbol or "UNKNOWN", side=row.side or "BUY",
            quantity=row.quantity or "1", limit_price=row.limit_price or "1",
            binding_schema_version=row.binding_schema_version or "1.0",
            agent_id=row.agent_id or "supervisor-agent",
            intent_version=row.intent_version or "1.0",
            policy_version=row.policy_version or "risk-v1",
            constraint_digest=row.constraint_digest or "",
            signature_mode=SignatureMode(row.signature_mode or "DISABLED"),
            canonical_intent_version=row.canonical_intent_version,
            intent_commitment_scheme=row.intent_commitment_scheme,
            intent_commitment=row.intent_commitment,
            commitment_salt=row.commitment_salt,
            signature_domain=row.signature_domain,
            authorization_nonce=row.authorization_nonce,
            signature_deadline=(
                _dt(row.signature_deadline) if row.signature_deadline else None
            ),
            signature_scheme=row.signature_scheme,
            expected_signer_address=row.expected_signer_address,
            expected_key_version=row.expected_key_version,
            verified_signer_address=row.verified_signer_address,
            signature_digest=row.signature_digest,
            signature_verified_at=(
                _dt(row.signature_verified_at) if row.signature_verified_at else None
            ),
            nonce_consumed_at=(
                _dt(row.nonce_consumed_at) if row.nonce_consumed_at else None
            ),
            status=ApprovalStatus(row.status), version=row.version,
            created_at=_dt(row.created_at), expires_at=_dt(row.expires_at),
            resolved_at=_dt(row.resolved_at) if row.resolved_at else None,
            resolved_by=row.resolved_by,
            resolution_reason_code=row.resolution_reason_code,
        )

    @staticmethod
    def _key_binding_row(value: ApproverKeyBinding) -> ApproverKeyBindingRow:
        return ApproverKeyBindingRow(
            binding_id=value.binding_id,
            approver_id=value.approver_id,
            signature_scheme=value.signature_scheme,
            signer_address=value.signer_address,
            key_version=value.key_version,
            deployment_domain=value.deployment_domain,
            environment=value.environment,
            status=value.status.value,
            active_slot=(
                "ACTIVE" if value.status == KeyBindingStatus.ACTIVE else None
            ),
            valid_from=_ms(value.valid_from),
            valid_until=_ms(value.valid_until) if value.valid_until else None,
            created_at=_ms(value.created_at),
            revoked_at=_ms(value.revoked_at) if value.revoked_at else None,
        )

    @staticmethod
    def _key_binding(row: ApproverKeyBindingRow) -> ApproverKeyBinding:
        return ApproverKeyBinding(
            binding_id=row.binding_id,
            approver_id=row.approver_id,
            signature_scheme=row.signature_scheme,
            signer_address=row.signer_address,
            key_version=row.key_version,
            deployment_domain=row.deployment_domain,
            environment=row.environment,
            status=KeyBindingStatus(row.status),
            valid_from=_dt(row.valid_from),
            valid_until=_dt(row.valid_until) if row.valid_until else None,
            created_at=_dt(row.created_at),
            revoked_at=_dt(row.revoked_at) if row.revoked_at else None,
        )

    async def save_proof_material(self, task_id: str, order: dict[str, Any]) -> None:
        proof_digest = order["proof_receipt"]["proof_digest"]
        async with get_session() as session:
            async with session.begin():
                row = await session.get(PrivateProofMaterialRow, task_id)
                if row is None:
                    session.add(PrivateProofMaterialRow(
                        task_id=task_id, order_id=order["order_id"],
                        proof_digest=proof_digest,
                        order_json=json.dumps(order, sort_keys=True),
                        created_at=_ms(),
                    ))
                elif row.proof_digest != proof_digest:
                    raise ProtocolError("PROOF_MATERIAL_CONFLICT", task_id)

    async def load_proof_material(self, task_id: str) -> dict[str, Any]:
        async with get_session() as session:
            row = await session.get(PrivateProofMaterialRow, task_id)
        if row is None:
            raise ProtocolError("PROOF_MATERIAL_NOT_FOUND", task_id)
        return json.loads(row.order_json)

    async def save_capsule(self, capsule: ConstraintCapsule) -> None:
        if not capsule.verify_integrity():
            raise ProtocolError("CONSTRAINT_TAMPERED", capsule.capsule_id)
        async with get_session() as session:
            async with session.begin():
                row = await session.get(ConstraintCapsuleRow, capsule.capsule_id)
                if row is None:
                    session.add(ConstraintCapsuleRow(
                        capsule_id=capsule.capsule_id, task_id=capsule.task_id,
                        constraint_digest=capsule.constraint_digest,
                        capsule_json=capsule.model_dump_json(),
                        expires_at=_ms(capsule.expires_at),
                    ))
                elif row.constraint_digest != capsule.constraint_digest:
                    raise ProtocolError("CONSTRAINT_CONFLICT", capsule.capsule_id)

    async def load_capsule(self, capsule_id: str) -> ConstraintCapsule:
        async with get_session() as session:
            row = await session.get(ConstraintCapsuleRow, capsule_id)
        if row is None:
            raise ProtocolError("CONSTRAINT_NOT_FOUND", capsule_id)
        capsule = ConstraintCapsule.model_validate_json(row.capsule_json)
        if not capsule.verify_integrity():
            raise ProtocolError("CONSTRAINT_TAMPERED", capsule_id)
        return capsule


from langgraph.checkpoint.base import (  # noqa: E402
    BaseCheckpointSaver, CheckpointTuple, get_checkpoint_id,
)


class SqliteLangGraphSaver(BaseCheckpointSaver):
    """Async LangGraph 1.1 checkpointer backed by the project's SQLite DB."""

    async def aget_tuple(self, config):
        values = config["configurable"]
        thread_id = values["thread_id"]
        namespace = values.get("checkpoint_ns", "")
        checkpoint_id = get_checkpoint_id(config)
        async with get_session() as session:
            query = select(LangGraphCheckpointRow).where(
                LangGraphCheckpointRow.thread_id == thread_id,
                LangGraphCheckpointRow.checkpoint_ns == namespace,
            )
            if checkpoint_id:
                query = query.where(
                    LangGraphCheckpointRow.checkpoint_id == checkpoint_id
                )
            else:
                query = query.order_by(
                    LangGraphCheckpointRow.created_at.desc(),
                    LangGraphCheckpointRow.id.desc(),
                ).limit(1)
            row = (await session.execute(query)).scalar_one_or_none()
            if row is None:
                return None
            writes = (await session.execute(select(LangGraphWriteRow).where(
                LangGraphWriteRow.thread_id == thread_id,
                LangGraphWriteRow.checkpoint_ns == namespace,
                LangGraphWriteRow.checkpoint_id == row.checkpoint_id,
            ).order_by(LangGraphWriteRow.write_index))).scalars().all()
        checkpoint = self.serde.loads_typed(
            (row.checkpoint_type, row.checkpoint_blob)
        )
        metadata = self.serde.loads_typed((row.metadata_type, row.metadata_blob))
        result_config = {
            "configurable": {
                "thread_id": thread_id, "checkpoint_ns": namespace,
                "checkpoint_id": row.checkpoint_id,
            }
        }
        parent = (
            {"configurable": {
                "thread_id": thread_id, "checkpoint_ns": namespace,
                "checkpoint_id": row.parent_checkpoint_id,
            }} if row.parent_checkpoint_id else None
        )
        return CheckpointTuple(
            config=result_config, checkpoint=checkpoint, metadata=metadata,
            pending_writes=[
                (
                    item.task_id, item.channel,
                    self.serde.loads_typed((item.value_type, item.value_blob)),
                )
                for item in writes
            ],
            parent_config=parent,
        )

    async def alist(
        self, config, *, filter=None, before=None, limit=None,
    ):
        if config is None:
            return
        current = await self.aget_tuple(config)
        if current is not None:
            yield current

    async def aput(self, config, checkpoint, metadata, new_versions):
        values = config["configurable"]
        thread_id = values["thread_id"]
        namespace = values.get("checkpoint_ns", "")
        checkpoint_type, checkpoint_blob = self.serde.dumps_typed(checkpoint)
        metadata_type, metadata_blob = self.serde.dumps_typed(metadata)
        async with get_session() as session:
            async with session.begin():
                existing = (await session.execute(
                    select(LangGraphCheckpointRow).where(
                        LangGraphCheckpointRow.thread_id == thread_id,
                        LangGraphCheckpointRow.checkpoint_ns == namespace,
                        LangGraphCheckpointRow.checkpoint_id == checkpoint["id"],
                    )
                )).scalar_one_or_none()
                if existing is None:
                    session.add(LangGraphCheckpointRow(
                        thread_id=thread_id, checkpoint_ns=namespace,
                        checkpoint_id=checkpoint["id"],
                        parent_checkpoint_id=values.get("checkpoint_id"),
                        checkpoint_type=checkpoint_type,
                        checkpoint_blob=checkpoint_blob,
                        metadata_type=metadata_type,
                        metadata_blob=metadata_blob, created_at=_ms(),
                    ))
        return {"configurable": {
            "thread_id": thread_id, "checkpoint_ns": namespace,
            "checkpoint_id": checkpoint["id"],
        }}

    async def aput_writes(
        self, config, writes, task_id, task_path="",
    ):
        values = config["configurable"]
        async with get_session() as session:
            async with session.begin():
                for index, (channel, value) in enumerate(writes):
                    value_type, value_blob = self.serde.dumps_typed(value)
                    exists = (await session.execute(
                        select(LangGraphWriteRow.id).where(
                            LangGraphWriteRow.thread_id == values["thread_id"],
                            LangGraphWriteRow.checkpoint_ns == values.get("checkpoint_ns", ""),
                            LangGraphWriteRow.checkpoint_id == values["checkpoint_id"],
                            LangGraphWriteRow.task_id == task_id,
                            LangGraphWriteRow.write_index == index,
                        )
                    )).scalar_one_or_none()
                    if exists is None:
                        session.add(LangGraphWriteRow(
                            thread_id=values["thread_id"],
                            checkpoint_ns=values.get("checkpoint_ns", ""),
                            checkpoint_id=values["checkpoint_id"],
                            task_id=task_id, task_path=task_path,
                            write_index=index, channel=channel,
                            value_type=value_type, value_blob=value_blob,
                        ))
