from dataclasses import replace

import pytest

from src.private_settlement.matcher import BatchInput, Intent, match_batch
from src.private_settlement.commitments import fill_leaf, fills_root
from src.private_settlement.eip712 import digest


def demo_batch() -> BatchInput:
    # 1 BTC = 100,000,000 tBTC atoms; 64,500 USDC/BTC = 645
    # tUSDC micro-atoms per tBTC satoshi (exact integer price unit).
    return BatchInput(
        batch_id="0x" + "aa" * 32,
        pair_id="0x" + "bb" * 32,
        base_token="0x" + "11" * 20,
        quote_token="0x" + "22" * 20,
        base_decimals=8,
        quote_decimals=6,
        chain_id=11155111,
        settlement_contract="0x" + "33" * 20,
        now=1_800_000_000,
        intents=(
            Intent("0x" + "01" * 32, "0x" + "a1" * 20, "BUY", 600_000_000, 660, 396_000_000_000, 450_000_000, 1, 1_800_000_100),
            Intent("0x" + "02" * 32, "0x" + "a2" * 20, "BUY", 400_000_000, 650, 260_000_000_000, 300_000_000, 1, 1_800_000_100),
            Intent("0x" + "03" * 32, "0x" + "a3" * 20, "SELL", 800_000_000, 640, 800_000_000, 512_000_000_000, 1, 1_800_000_100),
        ),
    )


def test_three_user_uniform_price_partial_fill_and_exact_quote_amounts():
    result = match_batch(demo_batch())
    assert result.clearing_price_quote_atoms_per_base_atom == 645
    assert result.total_base_atoms == 800_000_000
    assert result.allocations == (
        ("0x" + "01" * 32, 480_000_000),
        ("0x" + "02" * 32, 320_000_000),
        ("0x" + "03" * 32, 800_000_000),
    )
    assert result.unfilled == (
        ("0x" + "01" * 32, 120_000_000),
        ("0x" + "02" * 32, 80_000_000),
        ("0x" + "03" * 32, 0),
    )
    assert [(f.quantity_base_atoms, f.quote_amount_atoms) for f in result.fills] == [
        (480_000_000, 309_600_000_000),
        (320_000_000, 206_400_000_000),
    ]
    assert sum(f.quantity_base_atoms for f in result.fills) == result.total_base_atoms
    assert sum(f.quote_amount_atoms for f in result.fills) == 516_000_000_000
    assert result == match_batch(demo_batch())
    def hash_result(candidate):
        batch = demo_batch()
        leaves = [fill_leaf(
            batch.batch_id, fill.fill_index, fill.buy_intent_id, fill.sell_intent_id,
            fill.quantity_base_atoms, fill.price_quote_atoms_per_base_atom, fill.quote_amount_atoms,
        ) for fill in candidate.fills]
        batch_typed = {
            "batchId": batch.batch_id, "pairId": batch.pair_id,
            "baseToken": batch.base_token, "quoteToken": batch.quote_token,
            "clearingPriceQuoteAtomsPerBaseAtom": candidate.clearing_price_quote_atoms_per_base_atom,
            "totalBaseAtoms": candidate.total_base_atoms, "fillsHash": "0x" + fills_root(leaves).hex(),
            "intentRoot": "0x" + "33" * 32,
            "proofEvidenceRoot": "0x" + "44" * 32, "intentCheckRoot": "0x" + "55" * 32,
            "deadline": 1_800_000_090, "matcherVersion": "0x" + "66" * 32,
        }
        return digest("BatchV2", batch_typed, chain_id=batch.chain_id, verifying_contract=batch.settlement_contract)
    assert hash_result(result) == hash_result(match_batch(demo_batch()))


def test_pro_rata_remainder_is_assigned_by_intent_id_not_input_order():
    batch = demo_batch()
    orders = (
        replace(batch.intents[0], quantity_base_atoms=3, limit_price_quote_atoms_per_base_atom=2, max_pay_atoms=100, min_receive_atoms=0),
        replace(batch.intents[1], quantity_base_atoms=3, limit_price_quote_atoms_per_base_atom=2, max_pay_atoms=100, min_receive_atoms=0),
        replace(batch.intents[2], quantity_base_atoms=5, limit_price_quote_atoms_per_base_atom=1, max_pay_atoms=100, min_receive_atoms=0),
    )
    result = match_batch(replace(batch, intents=orders))
    assert result.total_base_atoms == 5
    assert dict(result.allocations)["0x" + "01" * 32] == 3
    assert dict(result.allocations)["0x" + "02" * 32] == 2
    assert match_batch(replace(batch, intents=tuple(reversed(orders)))) == result


def test_no_cross_and_invalid_replay_inputs_fail_closed():
    batch = demo_batch()
    no_cross = replace(batch, intents=(
        replace(batch.intents[0], limit_price_quote_atoms_per_base_atom=10),
        replace(batch.intents[2], limit_price_quote_atoms_per_base_atom=11),
    ))
    assert match_batch(no_cross).total_base_atoms == 0
    repeated_nonce = replace(batch, intents=(batch.intents[0], replace(batch.intents[1], owner=batch.intents[0].owner)))
    with pytest.raises(ValueError, match="DUPLICATE_OWNER_NONCE"):
        match_batch(repeated_nonce)
    expired = replace(batch, intents=(replace(batch.intents[0], deadline=batch.now), *batch.intents[1:]))
    with pytest.raises(ValueError, match="INTENT_EXPIRED"):
        match_batch(expired)


def test_pay_and_minimum_receive_bounds_are_applied_to_actual_allocations():
    batch = demo_batch()
    too_low_pay_cap = replace(batch, intents=(replace(batch.intents[0], max_pay_atoms=1), *batch.intents[1:]))
    with pytest.raises(ValueError, match="ALLOCATION_CONSTRAINT_FAILED"):
        match_batch(too_low_pay_cap)
    too_high_minimum = replace(batch, intents=(replace(batch.intents[0], min_receive_atoms=480_000_001), *batch.intents[1:]))
    with pytest.raises(ValueError, match="ALLOCATION_CONSTRAINT_FAILED"):
        match_batch(too_high_minimum)
