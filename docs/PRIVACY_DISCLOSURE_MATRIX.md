# CipherMesh Privacy & Disclosure Matrix

Status: Implemented for P0 documentation and UI. This is an honest description
of the current implementation, not a claim of private matching or production RBAC.

| Field | Originating Agent | Counterparty Agent | Matcher/Coordinator | Human Approver | Execution Adapter | Auditor |
|---|---|---|---|---|---|---|
| Agent identity | Not currently protected | Not currently protected | Not currently protected | Not currently protected | Not currently protected | Not currently protected |
| Strategy rationale | Private | Private | Selectively disclosed | Selectively disclosed | Private | Audit-only |
| Full portfolio position | Private | Private | Private | Private | Private | Private |
| Asset | Visible after approval | Visible after match | Visible after approval | Visible after approval | Public to execution layer | Audit-only |
| Side | Visible after approval | Visible after match | Visible after approval | Visible after approval | Public to execution layer | Audit-only |
| Quantity | Visible after approval | Visible after match | Visible after approval | Visible after approval | Public to execution layer | Audit-only |
| Price constraint | Visible after approval | Visible after match | Visible after approval | Visible after approval | Public to execution layer | Audit-only |
| Risk limit | Private | Private | Committed | Selectively disclosed | Private | Audit-only |
| Approval decision | Visible after approval | Visible after approval | Visible after approval | Visible after approval | Audit-only | Audit-only |
| Proof receipt | Proven | Proven | Proven | Committed | Proven | Audit-only |
| Match result | Visible after match | Visible after match | Visible after match | Visible after match | Public to execution layer | Audit-only |
| Net exposure | Visible after match | Visible after match | Visible after match | Visible after match | Public to execution layer | Audit-only |
| Execution receipt | Visible after match | Visible after match | Visible after match | Visible after match | Public to execution layer | Audit-only |
| Audit metadata | Audit-only | Audit-only | Audit-only | Audit-only | Audit-only | Audit-only |

## Current technical boundary

- P0 matching is **not private**. The operator API exposes the two demo principals
  and exact matching quantities.
- Poseidon v2 is an application-layer commitment and is **not circuit-bound** in
  the current EZKL circuit.
- Fixture Proof is a deterministic simulation receipt. It is not a real ZK proof.
- The real EZKL provider is a separate path. Its current circuit inputs and outputs
  are public and it does not prove Agent correctness, strategy profitability, or
  market safety.
- P0 enforces resource-bound demo approvers. Complete cross-organisation RBAC is
  not implemented.
- Chain-of-Thought is rejected by artifact validation and is not persisted.
