"""Residual ownership, child mandate, and explicit-action canonicalization."""

from __future__ import annotations

import uuid

from .canonical import digest_object
from .domain import NegotiationError, ResidualAction
from .schemas import (
    BoundedChildMandateV1,
    CreateResidualActionRequest,
    ResidualActionRequestV1,
    ResidualPositionV1,
)


def build_child_mandate(
    residual: ResidualPositionV1,
    request: CreateResidualActionRequest,
) -> BoundedChildMandateV1:
    if request.delegated_agent_id is None or request.limit_condition_commitment is None:
        raise NegotiationError(
            "CHILD_MANDATE_INCOMPLETE",
            "edge delegation requires delegated agent and limit commitment",
        )
    child_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"child:{residual.residual_id}:{request.action_nonce}"))
    return BoundedChildMandateV1(
        child_mandate_id=child_id,
        residual_id=residual.residual_id,
        owner_principal_id=residual.owner_principal_id,
        delegated_agent_id=request.delegated_agent_id,
        asset=residual.asset,
        side=residual.side,
        maximum_quantity=residual.quantity,
        approved_venues=request.approved_venues,
        limit_condition_commitment=request.limit_condition_commitment,
        maximum_slippage_bps=request.maximum_slippage_bps,
        deadline=request.deadline,
        gas_budget=request.gas_budget,
        unique_nonce=request.action_nonce,
        settlement_recipient=request.settlement_recipient or "",
    )


def build_action(
    residual: ResidualPositionV1,
    request: CreateResidualActionRequest,
    *,
    now_ms: int,
) -> ResidualActionRequestV1:
    if request.owner_principal_id != residual.owner_principal_id:
        raise NegotiationError("RESIDUAL_PRINCIPAL_MISMATCH", "only the residual principal may act", status_code=403)
    if request.owner_agent_id != residual.owner_agent_id:
        raise NegotiationError("RESIDUAL_AGENT_MISMATCH", "only the originating agent may act", status_code=403)
    if request.expected_residual_version != residual.version:
        raise NegotiationError("RESIDUAL_VERSION_CONFLICT", "residual version changed")
    if now_ms >= request.deadline:
        raise NegotiationError("RESIDUAL_ACTION_EXPIRED", "residual action has expired")
    route_actions = {
        ResidualAction.DIRECT_ROUTE_MOCK,
        ResidualAction.DELEGATE_EDGE_EXECUTION_MOCK,
    }
    if request.action in route_actions and (
        not request.approved_venues or request.settlement_recipient is None
    ):
        raise NegotiationError("RESIDUAL_ROUTE_NOT_BOUNDED", "route action lacks bounded public controls")
    child = (
        build_child_mandate(residual, request)
        if request.action == ResidualAction.DELEGATE_EDGE_EXECUTION_MOCK
        else None
    )
    payload = {
        "schema_version": "1",
        "residual_id": residual.residual_id,
        "agreement_id": residual.agreement_id,
        "session_id": residual.session_id,
        "owner_principal_id": request.owner_principal_id,
        "owner_agent_id": request.owner_agent_id,
        "action": request.action.value,
        "quantity": residual.quantity,
        "action_nonce": request.action_nonce,
        "deadline": request.deadline,
        "expected_residual_version": request.expected_residual_version,
        "approved_venues": request.approved_venues,
        "maximum_slippage_bps": request.maximum_slippage_bps,
        "settlement_recipient": request.settlement_recipient,
        "limit_condition_commitment": request.limit_condition_commitment,
        "gas_budget": request.gas_budget,
        "delegated_agent_id": request.delegated_agent_id,
        "child_mandate": child,
    }
    action_digest = digest_object("RESIDUAL_ACTION", payload)
    action_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"residual-action:{action_digest}"))
    return ResidualActionRequestV1(
        action_id=action_id,
        residual_id=residual.residual_id,
        owner_principal_id=request.owner_principal_id,
        owner_agent_id=request.owner_agent_id,
        action=request.action,
        action_nonce=request.action_nonce,
        deadline=request.deadline,
        expected_residual_version=request.expected_residual_version,
        approved_venues=request.approved_venues,
        maximum_slippage_bps=request.maximum_slippage_bps,
        settlement_recipient=request.settlement_recipient,
        limit_condition_commitment=request.limit_condition_commitment,
        gas_budget=request.gas_budget,
        delegated_agent_id=request.delegated_agent_id,
        child_mandate=child,
        action_digest=action_digest,
        created_at=now_ms,
    )
