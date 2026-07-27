from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .common import content_digest


class AgentManifest(BaseModel):
    agent_id: str = Field(min_length=1)
    agent_type: str = Field(min_length=1)
    version: str = Field(min_length=1)
    description: str
    capabilities: set[str] = Field(default_factory=set)
    allowed_tools: set[str] = Field(default_factory=set)
    accepted_artifact_types: set[str] = Field(default_factory=set)
    produced_artifact_types: set[str] = Field(default_factory=set)
    private_context_types: set[str] = Field(default_factory=set)
    privacy_level: Literal["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"]
    max_steps: int = Field(default=8, ge=1)
    timeout_seconds: float = Field(default=30, gt=0)
    disclosure_policy: dict[str, list[str]] = Field(default_factory=dict)
    manifest_digest: str = ""

    @model_validator(mode="after")
    def seal(self) -> "AgentManifest":
        expected = content_digest(self.model_dump(exclude={"manifest_digest"}, mode="json"))
        if self.manifest_digest and self.manifest_digest != expected:
            raise ValueError("manifest_digest does not match canonical manifest")
        self.manifest_digest = expected
        return self

    def verify_integrity(self) -> bool:
        return self.manifest_digest == content_digest(
            self.model_dump(exclude={"manifest_digest"}, mode="json")
        )
