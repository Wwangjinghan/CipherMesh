# Deprecated Layer 1 Perception Skeleton

This package is retained only for historical state-schema compatibility and its
legacy tests. It is not an alternative to the authoritative Agent Runtime.

New code must use `src.agent_runtime.DynamicAgentRuntime` and reusable
capabilities from `src.agents`. Production modules outside this package must not
import `src.layer1_perception`.

See `docs/MIGRATION_AND_COMPATIBILITY.md` before changing or removing any of
these schemas.
