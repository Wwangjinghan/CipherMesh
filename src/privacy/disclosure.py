"""Machine-readable disclosure boundary for the current P0 implementation."""

from __future__ import annotations


ROLES = [
    "Originating Agent",
    "Counterparty Agent",
    "Matcher/Coordinator",
    "Human Approver",
    "Execution Adapter",
    "Auditor",
]

DISCLOSURE_STATES = [
    "Private",
    "Committed",
    "Proven",
    "Selectively disclosed",
    "Visible after approval",
    "Visible after match",
    "Public to execution layer",
    "Audit-only",
    "Not currently protected",
]


def disclosure_matrix() -> dict:
    # These values describe current code paths, not a target architecture.
    rows = [
        ("Agent identity", ["Not currently protected"] * 6,
         "P0 operator APIs expose principal identifiers; full RBAC is not implemented."),
        ("Strategy rationale", ["Private", "Private", "Selectively disclosed", "Selectively disclosed", "Private", "Audit-only"],
         "Structured reason codes may be disclosed; Chain-of-Thought is rejected and never persisted."),
        ("Full portfolio position", ["Private"] * 6,
         "Not collected by the P0 demo."),
        ("Asset", ["Visible after approval", "Visible after match", "Visible after approval", "Visible after approval", "Public to execution layer", "Audit-only"],
         "Visible in approval, settlement, execution, and audit records."),
        ("Side", ["Visible after approval", "Visible after match", "Visible after approval", "Visible after approval", "Public to execution layer", "Audit-only"],
         "Bound by approval digest and proof receipt context."),
        ("Quantity", ["Visible after approval", "Visible after match", "Visible after approval", "Visible after approval", "Public to execution layer", "Audit-only"],
         "Exact quantity is disclosed in P0; it is not hidden by the current circuit."),
        ("Price constraint", ["Visible after approval", "Visible after match", "Visible after approval", "Visible after approval", "Public to execution layer", "Audit-only"],
         "Exact limit price is disclosed to matching and execution."),
        ("Risk limit", ["Private", "Private", "Committed", "Selectively disclosed", "Private", "Audit-only"],
         "Policy rules remain private; capsule digest and approved constraints are disclosed."),
        ("Approval decision", ["Visible after approval", "Visible after approval", "Visible after approval", "Visible after approval", "Audit-only", "Audit-only"],
         "Actor, version, digest, decision, and timestamps are durable audit data."),
        ("Proof receipt", ["Proven", "Proven", "Proven", "Committed", "Proven", "Audit-only"],
         "UI exposes receipt status/digest, not proof body. Fixture and real EZKL modes are distinct."),
        ("Match result", ["Visible after match", "Visible after match", "Visible after match", "Visible after match", "Public to execution layer", "Audit-only"],
         "P0 operator view exposes both counterparties; private matching is not implemented."),
        ("Net exposure", ["Visible after match", "Visible after match", "Visible after match", "Visible after match", "Public to execution layer", "Audit-only"],
         "Only residual exposure becomes an ExecutionJob."),
        ("Execution receipt", ["Visible after match", "Visible after match", "Visible after match", "Visible after match", "Public to execution layer", "Audit-only"],
         "Mock Router receipt only; no real-money or on-chain settlement claim."),
        ("Audit metadata", ["Audit-only", "Audit-only", "Audit-only", "Audit-only", "Audit-only", "Audit-only"],
         "Task trace IDs and shared correlation ID join the lifecycle."),
    ]
    return {
        "roles": ROLES,
        "states": DISCLOSURE_STATES,
        "rows": [
            {
                "field": field,
                "visibility": dict(zip(ROLES, values, strict=True)),
                "current_boundary": boundary,
            }
            for field, values, boundary in rows
        ],
        "implementation_boundary": {
            "matching_privacy": "not implemented; P0 matching is not private",
            "poseidon_v2": "application-layer commitment; not circuit-bound",
            "fixture_proof": "deterministic simulation receipt, not a real ZK proof",
            "real_ezkl": (
                "separate provider path; current circuit inputs and outputs are public, "
                "and it does not prove Agent correctness or profitability"
            ),
            "identity_enforcement": (
                "resource-bound demo approvers are enforced; complete RBAC is not implemented"
            ),
        },
    }
