from .witness_generator import generate_witness, Witness
from .zk_model import BollingerBandModel, BBOutput, decode_signal, SIGNAL_BUY, SIGNAL_SELL, SIGNAL_HOLD
from .proof_provider import (
    ProofProvider,
    ProofRequest,
    ProofReceipt,
    VerificationContext,
    VerificationResult,
    ProviderHealth,
    EZKLProofProvider,
    FixtureProofProvider,
    MockProofProvider,
    build_proof_provider,
    get_proof_provider,
)

__all__ = [
    "generate_witness",
    "Witness",
    "BollingerBandModel",
    "BBOutput",
    "decode_signal",
    "SIGNAL_BUY",
    "SIGNAL_SELL",
    "SIGNAL_HOLD",
    "EzklManager",
    "ProofProvider",
    "ProofRequest",
    "ProofReceipt",
    "VerificationContext",
    "VerificationResult",
    "ProviderHealth",
    "EZKLProofProvider",
    "FixtureProofProvider",
    "MockProofProvider",
    "build_proof_provider",
    "get_proof_provider",
]


def __getattr__(name: str):
    if name == "EzklManager":
        from .ezkl_manager import EzklManager
        return EzklManager
    raise AttributeError(name)
