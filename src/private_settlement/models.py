"""Frozen records for the CipherMesh private settlement V2 protocol."""

from dataclasses import dataclass
from typing import Literal

Signal = Literal[0, 1, 2]
Side = Literal[0, 1]  # 0 BUY, 1 SELL


@dataclass(frozen=True)
class IntentV2:
    intent_id: str
    owner: str
    pair_id: str
    base_token: str
    quote_token: str
    side: Side
    quantity_base_atoms: int
    limit_price_quote_atoms_per_base_atom: int
    max_pay_atoms: int
    min_receive_atoms: int
    nonce: int
    deadline: int
    policy_hash: str
    wallet_signature: str


@dataclass(frozen=True)
class ProofEvidence:
    intent_id: str
    proof_digest: str
    manifest_digest: str
    circuit_version_hash: str
    model_version_hash: str
    public_instances_digest: str
    signal: Signal
    verifier_build_hash: str
    verification_record_digest: str
    verified_at: int
    expires_at: int
    proof_reference: str


@dataclass(frozen=True)
class IntentCheck:
    intent_id: str
    intent_digest: str
    proof_evidence_digest: str
    recovered_signer: str
    signal: Signal
    side: Side
    quantity_base_atoms: int
    limit_price_quote_atoms_per_base_atom: int
    nonce: int
    intent_deadline: int
    policy_hash: str
    policy_version_hash: str
    outcome: Literal[1]


@dataclass(frozen=True)
class FillV2:
    batch_id: str
    fill_index: int
    buy_intent_id: str
    sell_intent_id: str
    quantity_base_atoms: int
    price_quote_atoms_per_base_atom: int
    quote_amount_atoms: int


@dataclass(frozen=True)
class BatchV2:
    batch_id: str
    pair_id: str
    base_token: str
    quote_token: str
    clearing_price_quote_atoms_per_base_atom: int
    total_base_atoms: int
    fills_hash: str
    proof_evidence_root: str
    intent_check_root: str
    deadline: int
    matcher_version: str


@dataclass(frozen=True)
class UserAllocationApprovalV2:
    batch_hash: str
    owner: str
    allocation_digest: str
    side: Side
    base_debit_atoms: int
    base_credit_atoms: int
    quote_debit_atoms: int
    quote_credit_atoms: int
    max_pay_atoms: int
    min_receive_atoms: int
    nonce: int
    deadline: int
    wallet_signature: str


@dataclass(frozen=True)
class BatchPermitV2:
    batch_hash: str
    proof_evidence_root: str
    intent_check_root: str
    policy_hash: str
    verifier_epoch: int
    permit_nonce: int
    issued_at: int
    deadline: int
    service_signature: str
