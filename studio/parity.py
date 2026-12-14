"""Differential test of the browser port against the protocol reference."""
import json
from pathlib import Path
import random
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from src.private_settlement.matcher import BatchInput, Intent, match_batch

rng = random.Random(2849)
cases = []
expected = []
for i in range(512):
    orders = []
    for side, count in [(0, rng.randint(2, 4)), (1, rng.randint(1, 4))]:
        for _ in range(count):
            orders.append(dict(id=f"{rng.getrandbits(256):064x}", side=side,
                               qty=rng.randint(1, 10**10), limit=rng.randint(600, 699)))
    rng.shuffle(orders)
    cases.append(orders)
    intents = tuple(Intent(r["id"], r["id"], "SELL" if r["side"] else "BUY",
                           r["qty"], r["limit"], 10**16, 0, 1, 1000) for r in orders)
    result = match_batch(BatchInput(str(i), "pair", "a", "b", 8, 6, 31337, "v2", 100, intents))
    expected.append([result.total_base_atoms, result.clearing_price_quote_atoms_per_base_atom,
                     [dict(result.allocations)[r["id"]] for r in orders],
                     [[f.buy_intent_id, f.sell_intent_id, f.quantity_base_atoms] for f in result.fills]])

script = """
import {match} from './match.mjs'
import fs from 'node:fs'
const actual=JSON.parse(fs.readFileSync(0,'utf8')).map(orders=>{
  const {volume,price,rows,legs}=match(orders)
  return [volume,price,rows.map(o=>o.fill),legs.map(l=>[l.buy,l.sell,l.qty])]
})
process.stdout.write(JSON.stringify(actual))
"""
actual = json.loads(subprocess.check_output(["node", "--input-type=module", "-e", script],
                                              input=json.dumps(cases).encode(), cwd=HERE))
if actual != expected:
    raise RuntimeError("Browser allocation diverged from protocol")
print("Matched 512 protocol books including non-crossing orders and pro-rata remainders")
