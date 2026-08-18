"""Application-layer signed approval primitives for the opt-in P1-A profile."""

from .commitments import INTENT_COMMITMENT_SCHEME, intent_commitment
from .encoding import CANONICAL_INTENT_VERSION, CanonicalIntentV1
from .signatures import (
    SIGNATURE_SCHEME,
    ApprovalSignatureEnvelope,
    build_approval_typed_data,
    recover_approval_signer,
)

__all__ = [
    "ApprovalSignatureEnvelope",
    "CANONICAL_INTENT_VERSION",
    "CanonicalIntentV1",
    "INTENT_COMMITMENT_SCHEME",
    "SIGNATURE_SCHEME",
    "build_approval_typed_data",
    "intent_commitment",
    "recover_approval_signer",
]
