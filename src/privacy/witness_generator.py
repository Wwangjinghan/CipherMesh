"""
src/privacy/witness_generator.py
─────────────────────────────────
Builds a Witness object from the Orchestrator's pipeline state.

Role in the ZK-Proof pipeline
──────────────────────────────
A ZK-SNARK (e.g. Groth16, PLONK) takes two classes of inputs:

  ┌─────────────────────────────────────────────────────────┐
  │  Private witness  (known only to the prover)            │
  │    • Full raw price series                              │
  │    • Internal strategy hyper-parameters                 │
  │    • Exchange credentials                               │
  ├─────────────────────────────────────────────────────────┤
  │  Public inputs   (known to both prover & verifier)      │
  │    • market_snapshot  — what the market looked like     │
  │    • risk_params      — rules that governed the trade   │
  │    • decision_summary — the final, committed decision   │
  │    • decision_hash    — Poseidon commitment to the above│
  │    • witness_hash     — integrity seal of this object   │
  └─────────────────────────────────────────────────────────┘

This module produces the PUBLIC portion (the Witness), which is attached
to every executed order.  The circuit will later verify:

  "I know a private price series P such that:
     Poseidon(P) == market_snapshot.prices_commitment  AND
     BollingerBands(P, window, std) produces the bands in market_snapshot  AND
     the risk rules in risk_params, applied to those bands, yield decision_hash"

Hash function: Poseidon (BN-254 / Halo2)
─────────────────────────────────────────
All commitments use ezkl.poseidon_hash, which is the same Poseidon permutation
that the ezkl ZK circuit uses natively.  This eliminates the SHA-256 gadget from
the constraint system, reducing circuit size by ~10× and proof generation time
proportionally.

Field-element encoding (LE 32-byte)
────────────────────────────────────
ezkl.poseidon_hash accepts list[str] of 64-char little-endian hex strings, each
representing one BN-254 scalar-field element.

  integer / scaled float → val.to_bytes(32, 'little').hex()
  short string (≤31 B)   → chunk bytes as LE int, same 32-byte encoding
  longer strings         → split into 31-byte chunks, one field element each

Call `witness_to_field_elements(w)` to get the flat integer vector ready to feed
into a proving system.
"""

from __future__ import annotations

import math
import re
import time
import unicodedata
from numbers import Real
from typing_extensions import TypedDict

import ezkl


# ── Precision constants for field-element encoding ────────────────────────────
PRICE_SCALE: int = 10 ** 8   # 8 decimal places  (e.g. 65000.12345678 → int)
RATIO_SCALE: int = 10 ** 8   # risk_cap, bandwidth, etc.
BN254_SCALAR_FIELD_MODULUS: int = (
    21888242871839275222246405745257275088548364400416034343698204186575808495617
)
MAX_FIELD_VALUE: int = BN254_SCALAR_FIELD_MODULUS - 1


# ── TypedDicts (serialisable, ZK-friendly) ────────────────────────────────────

class MarketSnapshot(TypedDict):
    """Public commitment to market conditions at signal time."""
    symbol: str
    exchange: str
    current_price: float
    prices_commitment: str   # Poseidon(price field elements) — single 64-char hex digest
    prices_count: int        # Number of candles included in the commitment
    bb_upper: float
    bb_middle: float
    bb_lower: float
    bb_bandwidth: float      # (upper - lower) / middle
    signal: str              # "BUY" | "SELL" | "HOLD"
    reason_code: str         # stable machine-verifiable strategy reason
    evidence_refs: list[str] # stable references, never private reasoning text
    signal_reason_digest: str  # Poseidon(normalised display reason)
    fetched_at: int          # Unix ms


class RiskParams(TypedDict):
    """Public risk-rule parameters that governed position sizing."""
    total_equity: float
    risk_cap: float              # e.g. 0.10  → 10 %
    max_allowed_notional: float  # total_equity × risk_cap
    stop_loss_pct: float         # fraction, e.g. 0.02
    take_profit_pct: float       # fraction, e.g. 0.04


class DecisionSummary(TypedDict):
    """Exact parameters of the proposed order."""
    action: str        # "BUY" | "SELL"
    order_type: str    # "LIMIT" | "MARKET"
    quantity: float
    entry_price: float
    stop_loss: float
    take_profit: float
    notional: float
    confidence: float  # Bollinger bandwidth at signal time


class Witness(TypedDict):
    """
    Canonical public-input object attached to every executed order.

    decision_hash  : Poseidon hash of the canonical field-element encoding of
                     `decision_summary`.  Binds the proof to this exact order;
                     any tampering invalidates the hash and breaks verification.

    witness_hash   : Poseidon hash of all other Witness fields flattened into
                     field elements.  Integrity seal — lets a verifier confirm
                     that no field was altered after the Witness was built.
    """
    witness_version: str
    created_at: int            # Unix ms when the Witness was generated
    market_snapshot: MarketSnapshot
    risk_params: RiskParams
    decision_summary: DecisionSummary
    decision_hash: str         # 64-char hex Poseidon digest
    witness_hash: str          # 64-char hex Poseidon digest


# ── Field-element helpers ─────────────────────────────────────────────────────

def _int_to_fe(n: int) -> str:
    """Encode a non-negative integer as a little-endian 32-byte hex field element."""
    if isinstance(n, bool) or not isinstance(n, int):
        raise TypeError("field element must be an integer")
    if not 0 <= n <= MAX_FIELD_VALUE:
        raise ValueError(f"field element must be between 0 and {MAX_FIELD_VALUE}")
    return n.to_bytes(32, "little").hex()


def _str_to_fes(s: str) -> list[str]:
    """
    Encode a UTF-8 string as one or more field elements.

    Each 31-byte chunk of the UTF-8 representation is treated as a little-endian
    integer (max 248 bits, safely below the BN-254 field modulus).  An empty
    string maps to a single zero element so the encoding is never empty.
    """
    b = s.encode("utf-8")
    if not b:
        return [_int_to_fe(0)]
    result = []
    for i in range(0, len(b), 31):
        chunk = b[i : i + 31]
        val = int.from_bytes(chunk, "little")
        result.append(_int_to_fe(val))
    return result


def _float_to_fe(v: float, scale: int = PRICE_SCALE) -> str:
    if isinstance(v, bool) or not isinstance(v, Real):
        raise TypeError("field value must be a real number")
    if not math.isfinite(float(v)):
        raise ValueError("field value must be finite")
    return _int_to_fe(round(v * scale))


def _fe_to_int(value: str) -> int:
    """Decode a 32-byte little-endian Poseidon field element."""
    if not isinstance(value, str):
        raise TypeError("Poseidon digest must be a hex string")
    if len(value) != 64:
        raise ValueError("Poseidon digest must contain exactly 32 bytes")
    try:
        raw = bytes.fromhex(value)
    except ValueError as exc:
        raise ValueError("Poseidon digest must be valid hexadecimal") from exc
    decoded = int.from_bytes(raw, "little")
    if decoded > MAX_FIELD_VALUE:
        raise ValueError("Poseidon digest is outside the supported field range")
    return decoded


def _require_real(
    name: str,
    value: object,
    *,
    minimum: float = 0.0,
    maximum: float | None = None,
    positive: bool = False,
) -> None:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise TypeError(f"{name} must be a real number")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be finite")
    if positive and numeric <= minimum:
        raise ValueError(f"{name} must be greater than {minimum}")
    if not positive and numeric < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    if maximum is not None and numeric > maximum:
        raise ValueError(f"{name} must be at most {maximum}")
    scaled = round(numeric * PRICE_SCALE)
    if scaled > MAX_FIELD_VALUE:
        raise ValueError(f"{name} is too large for a Poseidon field element")


def _validate_inputs(
    *,
    prices: list[float],
    current_price: float,
    fetched_at: int,
    symbol: str,
    exchange: str,
    bb_upper: float,
    bb_middle: float,
    bb_lower: float,
    bb_bandwidth: float,
    signal: str,
    signal_reason: str,
    reason_code: str,
    evidence_refs: list[str],
    total_equity: float,
    risk_cap: float,
    max_allowed_notional: float,
    action: str,
    order_type: str,
    quantity: float,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    notional: float,
    confidence: float,
    stop_loss_pct: float,
    take_profit_pct: float,
) -> None:
    """Reject malformed public inputs before encoding them into the field."""
    if not isinstance(prices, list):
        raise TypeError("prices must be a list of real numbers")
    if not prices:
        raise ValueError("prices must not be empty")
    for index, price in enumerate(prices):
        _require_real(f"prices[{index}]", price, positive=True)

    for name, value in (
        ("current_price", current_price),
        ("bb_upper", bb_upper),
        ("bb_middle", bb_middle),
        ("bb_lower", bb_lower),
        ("total_equity", total_equity),
        ("quantity", quantity),
        ("entry_price", entry_price),
        ("stop_loss", stop_loss),
        ("take_profit", take_profit),
        ("notional", notional),
    ):
        _require_real(name, value, positive=True)
    for name, value in (
        ("bb_bandwidth", bb_bandwidth),
        ("max_allowed_notional", max_allowed_notional),
        ("confidence", confidence),
    ):
        _require_real(name, value)
    for name, value in (
        ("risk_cap", risk_cap),
        ("stop_loss_pct", stop_loss_pct),
        ("take_profit_pct", take_profit_pct),
    ):
        _require_real(name, value, maximum=1.0)

    if not bb_upper >= bb_middle >= bb_lower:
        raise ValueError("Bollinger bands must satisfy upper >= middle >= lower")
    if isinstance(fetched_at, bool) or not isinstance(fetched_at, int):
        raise TypeError("fetched_at must be an integer Unix timestamp in milliseconds")
    if fetched_at < 0:
        raise ValueError("fetched_at must be non-negative")
    _int_to_fe(fetched_at)

    for name, value, allow_empty in (
        ("symbol", symbol, False),
        ("exchange", exchange, False),
        ("signal_reason", signal_reason, True),
        ("reason_code", reason_code, False),
    ):
        if not isinstance(value, str):
            raise TypeError(f"{name} must be a string")
        if not allow_empty and not value:
            raise ValueError(f"{name} must not be empty")
    if len(signal_reason) > 4096:
        raise ValueError("signal_reason must not exceed 4096 characters")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", reason_code):
        raise ValueError("reason_code must be an uppercase machine identifier")
    if not isinstance(evidence_refs, list):
        raise TypeError("evidence_refs must be a list of strings")
    if not evidence_refs or any(
        not isinstance(ref, str) or not ref or len(ref) > 128
        for ref in evidence_refs
    ):
        raise ValueError("evidence_refs must contain non-empty stable references")
    if signal not in {"BUY", "SELL", "HOLD"}:
        raise ValueError("signal must be BUY, SELL, or HOLD")
    if action not in {"BUY", "SELL"}:
        raise ValueError("action must be BUY or SELL")
    if order_type not in {"LIMIT", "MARKET"}:
        raise ValueError("order_type must be LIMIT or MARKET")


def _poseidon(field_elements: list[str]) -> str:
    """Return a single 64-char hex Poseidon digest over the given field elements."""
    return ezkl.poseidon_hash(field_elements)[0]


def _normalise_signal_reason(reason: str) -> str:
    """Canonicalise display text before binding only its digest."""
    if not isinstance(reason, str):
        raise TypeError("signal_reason must be a string")
    normalised = unicodedata.normalize("NFKC", reason)
    return " ".join(normalised.split()).casefold()


def _reason_digest(reason: str) -> str:
    return _poseidon(_str_to_fes(_normalise_signal_reason(reason)))


def _default_reason_metadata(signal: str) -> tuple[str, list[str]]:
    if signal == "BUY":
        return (
            "BB_PRICE_BELOW_LOWER",
            ["market.current_price", "bollinger.lower"],
        )
    if signal == "SELL":
        return (
            "BB_PRICE_ABOVE_UPPER",
            ["market.current_price", "bollinger.upper"],
        )
    return (
        "BB_PRICE_INSIDE_BANDS",
        ["market.current_price", "bollinger.lower", "bollinger.upper"],
    )


# ── Commitment builders ───────────────────────────────────────────────────────

def _commit_prices(prices: list[float]) -> str:
    """Poseidon commitment to the raw price series (scaled to integers)."""
    fes = [_float_to_fe(p, PRICE_SCALE) for p in prices]
    return _poseidon(fes)


def _commit_decision(ds: DecisionSummary) -> str:
    """Poseidon commitment to the decision summary."""
    fes = (
        _str_to_fes(ds["action"])
        + _str_to_fes(ds["order_type"])
        + [_float_to_fe(ds["quantity"])]
        + [_float_to_fe(ds["entry_price"])]
        + [_float_to_fe(ds["stop_loss"])]
        + [_float_to_fe(ds["take_profit"])]
        + [_float_to_fe(ds["notional"])]
        + [_float_to_fe(ds["confidence"], RATIO_SCALE)]
    )
    return _poseidon(fes)


def _commit_witness(
    witness_version: str,
    created_at: int,
    ms: MarketSnapshot,
    rp: RiskParams,
    ds: DecisionSummary,
    decision_hash: str,
) -> str:
    """
    Poseidon integrity seal over all Witness fields (excluding witness_hash itself).

    The digest covers:
      • created_at + witness_version string
      • market_snapshot: price commitment, numeric fields, signal string
      • risk_params: all numeric fields
      • decision_summary: via its own decision_hash (already committed)
    """
    fes = (
        # header
        _str_to_fes(witness_version)
        + [_int_to_fe(created_at)]
        # market snapshot
        + [decision_hash]                           # 64-char hex → treated as raw LE bytes
        + [ms["prices_commitment"]]
        + [_int_to_fe(ms["prices_count"])]
        + [_int_to_fe(ms["fetched_at"])]
        + [_float_to_fe(ms["current_price"])]
        + [_float_to_fe(ms["bb_upper"])]
        + [_float_to_fe(ms["bb_middle"])]
        + [_float_to_fe(ms["bb_lower"])]
        + [_float_to_fe(ms["bb_bandwidth"], RATIO_SCALE)]
        + _str_to_fes(ms["signal"])
        + _str_to_fes(ms["reason_code"])
        + [_int_to_fe(len(ms["evidence_refs"]))]
        + [
            field_element
            for evidence_ref in ms["evidence_refs"]
            for field_element in _str_to_fes(evidence_ref)
        ]
        + [ms["signal_reason_digest"]]
        + _str_to_fes(ms["symbol"])
        + _str_to_fes(ms["exchange"])
        # risk params
        + [_float_to_fe(rp["total_equity"])]
        + [_float_to_fe(rp["risk_cap"], RATIO_SCALE)]
        + [_float_to_fe(rp["max_allowed_notional"])]
        + [_float_to_fe(rp["stop_loss_pct"], RATIO_SCALE)]
        + [_float_to_fe(rp["take_profit_pct"], RATIO_SCALE)]
    )
    return _poseidon(fes)


# ── Public API ────────────────────────────────────────────────────────────────

def generate_witness(
    *,
    prices: list[float],
    current_price: float,
    fetched_at: int,
    symbol: str,
    exchange: str,
    bb_upper: float,
    bb_middle: float,
    bb_lower: float,
    bb_bandwidth: float,
    signal: str,
    signal_reason: str,
    total_equity: float,
    risk_cap: float,
    max_allowed_notional: float,
    action: str,
    order_type: str,
    quantity: float,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    notional: float,
    confidence: float,
    stop_loss_pct: float = 0.02,
    take_profit_pct: float = 0.04,
    reason_code: str | None = None,
    evidence_refs: list[str] | None = None,
) -> Witness:
    """
    Build and seal a Witness from the fully-resolved pipeline outputs.

    Parameters mirror the fields produced by Miner → Alpha → Risk → Orchestrator,
    making the call site explicit and avoiding silent field mismatches.
    """
    default_reason_code, default_evidence_refs = _default_reason_metadata(signal)
    resolved_reason_code = reason_code or default_reason_code
    resolved_evidence_refs = sorted(set(evidence_refs or default_evidence_refs))
    signal_reason_digest = _reason_digest(signal_reason)

    _validate_inputs(
        prices=prices,
        current_price=current_price,
        fetched_at=fetched_at,
        symbol=symbol,
        exchange=exchange,
        bb_upper=bb_upper,
        bb_middle=bb_middle,
        bb_lower=bb_lower,
        bb_bandwidth=bb_bandwidth,
        signal=signal,
        signal_reason=signal_reason,
        reason_code=resolved_reason_code,
        evidence_refs=resolved_evidence_refs,
        total_equity=total_equity,
        risk_cap=risk_cap,
        max_allowed_notional=max_allowed_notional,
        action=action,
        order_type=order_type,
        quantity=quantity,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        notional=notional,
        confidence=confidence,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
    )

    # 1. Market snapshot ───────────────────────────────────────────────────────
    market_snapshot = MarketSnapshot(
        symbol=symbol,
        exchange=exchange,
        current_price=current_price,
        prices_commitment=_commit_prices(prices),
        prices_count=len(prices),
        bb_upper=bb_upper,
        bb_middle=bb_middle,
        bb_lower=bb_lower,
        bb_bandwidth=bb_bandwidth,
        signal=signal,
        reason_code=resolved_reason_code,
        evidence_refs=resolved_evidence_refs,
        signal_reason_digest=signal_reason_digest,
        fetched_at=fetched_at,
    )

    # 2. Risk parameters ───────────────────────────────────────────────────────
    risk_params = RiskParams(
        total_equity=total_equity,
        risk_cap=risk_cap,
        max_allowed_notional=max_allowed_notional,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
    )

    # 3. Decision summary ──────────────────────────────────────────────────────
    decision_summary = DecisionSummary(
        action=action,
        order_type=order_type,
        quantity=quantity,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        notional=notional,
        confidence=confidence,
    )

    # 4. Commit the decision ───────────────────────────────────────────────────
    decision_hash = _commit_decision(decision_summary)

    # 5. Seal with Poseidon over the whole partial Witness ────────────────────
    created_at = int(time.time() * 1000)
    witness_version = "2.0.0"
    witness_hash = _commit_witness(
        witness_version, created_at,
        market_snapshot, risk_params, decision_summary, decision_hash,
    )

    return Witness(
        witness_version=witness_version,
        created_at=created_at,
        market_snapshot=market_snapshot,
        risk_params=risk_params,
        decision_summary=decision_summary,
        decision_hash=decision_hash,
        witness_hash=witness_hash,
    )


def witness_to_field_elements(w: Witness) -> list[int]:
    """
    Flatten the Witness into a vector of non-negative integers suitable
    for direct use as public inputs in a ZK circuit (e.g. snarkjs, bellman).

    Encoding conventions
    ────────────────────
    float  → round(value × PRICE_SCALE)   [PRICE_SCALE = 10^8]
    bool   → 0 | 1
    str    → omitted (hashes are 32-byte Poseidon digests stored as LE int)
    hash   → one little-endian integer decoded from the Poseidon digest

    The ordering here IS the circuit's expected public-input wire order.
    Any change must be mirrored in the corresponding .circom / .zok file.
    """
    ms = w["market_snapshot"]
    rp = w["risk_params"]
    ds = w["decision_summary"]

    prices_commit_int = _fe_to_int(ms["prices_commitment"])
    decision_hash_int = _fe_to_int(w["decision_hash"])
    witness_hash_int = _fe_to_int(w["witness_hash"])

    return [
        # ── market snapshot ────────────────────────────────────────────
        round(ms["current_price"]   * PRICE_SCALE),
        round(ms["bb_upper"]        * PRICE_SCALE),
        round(ms["bb_middle"]       * PRICE_SCALE),
        round(ms["bb_lower"]        * PRICE_SCALE),
        round(ms["bb_bandwidth"]    * RATIO_SCALE),
        ms["prices_count"],
        ms["fetched_at"],
        prices_commit_int,
        # ── risk parameters ────────────────────────────────────────────
        round(rp["total_equity"]         * PRICE_SCALE),
        round(rp["risk_cap"]             * RATIO_SCALE),
        round(rp["max_allowed_notional"] * PRICE_SCALE),
        round(rp["stop_loss_pct"]        * RATIO_SCALE),
        round(rp["take_profit_pct"]      * RATIO_SCALE),
        # ── decision summary ───────────────────────────────────────────
        round(ds["quantity"]      * PRICE_SCALE),
        round(ds["entry_price"]   * PRICE_SCALE),
        round(ds["stop_loss"]     * PRICE_SCALE),
        round(ds["take_profit"]   * PRICE_SCALE),
        round(ds["notional"]      * PRICE_SCALE),
        round(ds["confidence"]    * RATIO_SCALE),
        # ── commitment hashes (full 256-bit Poseidon digest as int) ────
        decision_hash_int,
        witness_hash_int,
    ]
