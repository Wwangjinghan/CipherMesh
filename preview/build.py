"""Build the standalone walkthrough from the repository's V2 matcher and schemas."""
import ast
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from src.private_settlement.matcher import BatchInput, Intent, match_batch

def scenario(size, ask):
    orders = []
    for i, (side, qty, price) in enumerate([("BUY", 6, 660), ("BUY", 4, 650), ("SELL", size, ask)], 1):
        atoms = qty * 10**8
        cap = atoms * price if side == "BUY" else atoms
        orders.append(Intent(f"0x{i:064x}", f"desk{i}", side, atoms, price, cap, 0, 1, 100))
    batch = BatchInput("preview", "test", "tBTC", "tUSDC", 8, 6, 31337, "demo", 1, tuple(orders))
    result = match_batch(batch)
    price = result.clearing_price_quote_atoms_per_base_atom
    rows = [dict(id=o.intent_id, side=int(o.side == "SELL"), qty=o.quantity_base_atoms,
                 limit=o.limit_price_quote_atoms_per_base_atom, cap=o.max_pay_atoms,
                 fill=dict(result.allocations)[o.intent_id]) for o in orders]
    legs = [[f.buy_intent_id, f.sell_intent_id, f.quantity_base_atoms, f.price_quote_atoms_per_base_atom,
             f.quote_amount_atoms] for f in result.fills]
    return dict(rows=rows, price=price, volume=result.total_base_atoms, legs=legs)

def constants(module, names):
    tree = ast.parse((ROOT / "src/private_settlement" / module).read_text(encoding="utf8"))
    return {node.targets[0].id: ast.literal_eval(node.value) for node in tree.body
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in names}

if __name__ == "__main__":
    data = constants("eip712.py", {"TYPES", "DOMAIN_NAME", "DOMAIN_VERSION"})
    data.update(constants("commitments.py", {"FILL_TYPE"}))
    data["cases"] = {f"{size}-{ask}": scenario(size, ask) for size in range(1, 13) for ask in (640, 670)}
    if sys.argv[1:] == ["--json"]:
        print(json.dumps(data))
        sys.exit(0)
    ethers = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "contracts/node_modules/ethers"
    page = (HERE / "index.html").read_text(encoding="utf8")
    for key, value in {"DATA": json.dumps(data, separators=(",", ":")),
                       "LIB": (ethers / "dist/ethers.umd.min.js").read_text(encoding="utf8"),
                       "LICENSE": (ethers / "LICENSE.md").read_text(encoding="utf8"),
                       "APP": (HERE / "app.js").read_text(encoding="utf8")}.items():
        page = page.replace("/*" + key + "*/", value)
    Path(sys.argv[1]).write_text(page, encoding="utf8")
