# Runtime and HITL

`DynamicAgentRuntime` executes one bounded LangGraph action per persisted
iteration. The deterministic Supervisor chooses only from the state's validated
action set. Step, tool, token and replan budgets prevent unbounded loops.

BUY/SELL tasks pause at `WAITING_APPROVAL`. The approval record binds:

- proposed intent Artifact;
- Signal and Risk Artifact IDs;
- Constraint capsule;
- task, trace and thread;
- version, expiry and approval digest.

The API accepts only `APPROVED` or `REJECTED` decisions for that exact version.
Operator identity is supplied by the backend authorization dependency, not
trusted from a frontend-generated “approved” state. Repeated identical
decisions are idempotent; stale versions and conflicting decisions return 409.

Runtime state, LangGraph checkpoint blobs, high-level checkpoints, events,
budgets and node Journal rows are durable. Resume revalidates Artifact
integrity, approval, constraint expiry and completed side-effect boundaries.
Checkpoint is durable execution state; it is not long-term semantic memory and
does not persist Chain-of-Thought.
