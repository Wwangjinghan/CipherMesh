from __future__ import annotations

import json
import time
import uuid
from typing import Any

from sqlalchemy import BigInteger, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from src.layer2_cow.db import Base, get_session

from .artifacts import FederatedArtifact
from .errors import ProtocolError
from .manifests import AgentManifest


class AgentManifestRow(Base):
    __tablename__ = "agent_manifests"
    agent_id: Mapped[str] = mapped_column(String, primary_key=True)
    version: Mapped[str] = mapped_column(String, primary_key=True)
    manifest_digest: Mapped[str] = mapped_column(String, nullable=False)
    manifest_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AgentRunRow(Base):
    __tablename__ = "agent_runs"
    run_id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(String, index=True)
    trace_id: Mapped[str] = mapped_column(String, index=True)
    agent_id: Mapped[str] = mapped_column(String)
    agent_version: Mapped[str] = mapped_column(String)
    input_artifact_ids_json: Mapped[str] = mapped_column(Text)
    output_artifact_ids_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String)
    started_at: Mapped[int] = mapped_column(BigInteger)
    completed_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)


class FederatedArtifactRow(Base):
    __tablename__ = "federated_artifacts"
    artifact_id: Mapped[str] = mapped_column(String, primary_key=True)
    artifact_type: Mapped[str] = mapped_column(String, index=True)
    task_id: Mapped[str] = mapped_column(String, index=True)
    trace_id: Mapped[str] = mapped_column(String, index=True)
    producer_agent_id: Mapped[str] = mapped_column(String)
    payload_digest: Mapped[str] = mapped_column(String, index=True)
    parent_ids_json: Mapped[str] = mapped_column(Text)
    artifact_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[int] = mapped_column(BigInteger)


class ToolInvocationRow(Base):
    __tablename__ = "tool_invocations"
    invocation_id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(String, index=True)
    trace_id: Mapped[str] = mapped_column(String, index=True)
    caller_agent: Mapped[str] = mapped_column(String)
    tool_name: Mapped[str] = mapped_column(String)
    tool_version: Mapped[str] = mapped_column(String)
    arguments_digest: Mapped[str] = mapped_column(String)
    result_artifact_id: Mapped[str | None] = mapped_column(String, nullable=True)
    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    permission_result: Mapped[str] = mapped_column(String)
    duration_ms: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String)
    error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[int] = mapped_column(BigInteger)


class ArtifactStore:
    async def save_manifest(self, manifest: AgentManifest) -> None:
        if not manifest.verify_integrity():
            raise ProtocolError("MANIFEST_TAMPERED", "manifest integrity failed")
        async with get_session() as session:
            async with session.begin():
                row = await session.get(
                    AgentManifestRow, (manifest.agent_id, manifest.version)
                )
                if row is None:
                    session.add(AgentManifestRow(
                        agent_id=manifest.agent_id, version=manifest.version,
                        manifest_digest=manifest.manifest_digest,
                        manifest_json=manifest.model_dump_json(),
                        created_at=int(time.time() * 1000),
                    ))
                elif row.manifest_digest != manifest.manifest_digest:
                    raise ProtocolError("MANIFEST_CONFLICT", "version already has different content")

    async def save_artifact(self, artifact: FederatedArtifact) -> None:
        if not artifact.verify_integrity():
            raise ProtocolError("ARTIFACT_TAMPERED", "artifact integrity failed")
        async with get_session() as session:
            async with session.begin():
                if artifact.parent_artifact_ids:
                    found = set((await session.execute(
                        select(FederatedArtifactRow.artifact_id).where(
                            FederatedArtifactRow.artifact_id.in_(artifact.parent_artifact_ids)
                        )
                    )).scalars().all())
                    missing = set(artifact.parent_artifact_ids) - found
                    if missing:
                        raise ProtocolError("PARENT_ARTIFACT_MISSING", str(sorted(missing)))
                session.add(FederatedArtifactRow(
                    artifact_id=artifact.artifact_id,
                    artifact_type=artifact.artifact_type,
                    task_id=artifact.task_id, trace_id=artifact.trace_id,
                    producer_agent_id=artifact.producer_agent_id,
                    payload_digest=artifact.payload_digest,
                    parent_ids_json=json.dumps(artifact.parent_artifact_ids),
                    artifact_json=artifact.model_dump_json(),
                    created_at=int(artifact.created_at.timestamp() * 1000),
                    expires_at=int(artifact.expires_at.timestamp() * 1000),
                ))

    async def get_artifact(self, artifact_id: str) -> FederatedArtifact:
        async with get_session() as session:
            row = await session.get(FederatedArtifactRow, artifact_id)
        if row is None:
            raise ProtocolError("ARTIFACT_NOT_FOUND", artifact_id)
        artifact = FederatedArtifact.model_validate_json(row.artifact_json)
        if not artifact.verify_integrity():
            raise ProtocolError("ARTIFACT_TAMPERED", artifact_id)
        return artifact

    async def lineage(self, artifact_id: str) -> list[FederatedArtifact]:
        result, seen, pending = [], set(), [artifact_id]
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            artifact = await self.get_artifact(current)
            result.append(artifact)
            seen.add(current)
            pending.extend(artifact.parent_artifact_ids)
        return result

    async def trace_audit(self, trace_id: str) -> dict[str, Any]:
        async with get_session() as session:
            artifacts = (await session.execute(
                select(FederatedArtifactRow).where(
                    FederatedArtifactRow.trace_id == trace_id
                )
            )).scalars().all()
            runs = (await session.execute(
                select(AgentRunRow).where(AgentRunRow.trace_id == trace_id)
            )).scalars().all()
            invocations = (await session.execute(
                select(ToolInvocationRow).where(
                    ToolInvocationRow.trace_id == trace_id
                )
            )).scalars().all()
        return {
            "trace_id": trace_id,
            "artifacts": [
                {"artifact_id": r.artifact_id, "artifact_type": r.artifact_type,
                 "producer_agent_id": r.producer_agent_id,
                 "payload_digest": r.payload_digest,
                 "parent_artifact_ids": json.loads(r.parent_ids_json)}
                for r in artifacts
            ],
            "runs": [
                {"run_id": r.run_id, "agent_id": r.agent_id, "status": r.status,
                 "input_artifact_ids": json.loads(r.input_artifact_ids_json),
                 "output_artifact_ids": json.loads(r.output_artifact_ids_json),
                 "error_code": r.error_code}
                for r in runs
            ],
            "tool_invocations": [
                {"invocation_id": r.invocation_id, "caller_agent": r.caller_agent,
                 "tool_name": r.tool_name, "permission_result": r.permission_result,
                 "status": r.status, "error_code": r.error_code}
                for r in invocations
            ],
        }

    async def start_run(self, task_id: str, trace_id: str, manifest: AgentManifest,
                        inputs: list[str]) -> str:
        run_id = str(uuid.uuid4())
        async with get_session() as session:
            async with session.begin():
                session.add(AgentRunRow(
                    run_id=run_id, task_id=task_id, trace_id=trace_id,
                    agent_id=manifest.agent_id, agent_version=manifest.version,
                    input_artifact_ids_json=json.dumps(inputs),
                    output_artifact_ids_json="[]", status="RUNNING",
                    started_at=int(time.time() * 1000),
                ))
        return run_id

    async def finish_run(self, run_id: str, outputs: list[str], *,
                         status: str = "COMPLETED", error_code: str | None = None,
                         error_summary: str | None = None) -> None:
        async with get_session() as session:
            async with session.begin():
                row = await session.get(AgentRunRow, run_id)
                if row is None:
                    raise ProtocolError("RUN_NOT_FOUND", run_id)
                row.output_artifact_ids_json = json.dumps(outputs)
                row.status, row.error_code, row.error_summary = status, error_code, error_summary
                row.completed_at = int(time.time() * 1000)

    async def record_invocation(self, **values: Any) -> None:
        async with get_session() as session:
            async with session.begin():
                session.add(ToolInvocationRow(**values))
