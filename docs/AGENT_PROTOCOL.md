# Agent Protocol

Each Agent publishes a versioned `AgentManifest` declaring capabilities,
allowed tools, accepted/produced Artifact types, and private-context classes.
Effective permission is the intersection of manifest permission and `TaskSpec`
scope.

Artifacts are canonical Pydantic payloads with producer identity, lineage,
expiry, privacy label and SHA-256 content digest. That digest is an integrity
mechanism, not a signature and not the Poseidon Witness commitment.

Research receives untrusted local documents and can only call
`research.search`. Quant computes structured signals. Risk owns restricted
policy context and emits a minimal decision plus `ConstraintCapsule`.
Supervisor coordinates but cannot use Risk-only tools or bypass the capsule.

Forbidden behavior is rejected before tool execution and recorded in
`ToolInvocationRow` without raw secret arguments. Chain-of-Thought fields are
forbidden from Artifact payloads.

The fixed workflow in `src.agent_protocol.workflow` is retained for
compatibility and benchmark comparison. New callers use the Dynamic Runtime.
