// Deliberately import the verifier and planner without the execution bundle.
import { verifyDesk, verifyBudget } from "./desk-proof.mjs"
import { observe, simulate, assess, approvePlan, parseOrders, template } from "./planner.mjs"
import { match } from "./match.mjs"
import fs from "node:fs"
import assert from "node:assert/strict"

const read = (path) => JSON.parse(fs.readFileSync(path, "utf8"))
const { samples } = read("build/samples.json")
const film = read("showcase/CipherMesh-receipt.json")
const reader = fs.readFileSync("dist/CipherMesh-Verify.html", "utf8")
const recorded = read("showcase/CipherMesh-case.json")
assert.deepEqual(read("build/desk.json"), read("showcase/CipherMesh-case.desk.json"))
assert(reader.includes(recorded.owners[2]))
for (const addr of recorded.owners.filter((_, i) => i !== 2)) assert(!reader.includes(addr))
assert(reader.length < 500000)
for (const a of film.owners.slice(3)) assert(!reader.includes(a))
assert(
  !reader.includes(fs.readFileSync("build/budget.zkey").subarray(0, 200).toString("base64").slice(0, 212)),
)
let negatives = 0
for (const [i, s] of samples.entries()) {
  const r = verifyDesk(s)
  assert.equal(r.owner, film.owners[i + 2])
  assert.equal(r.batchHash, film.batchHash)
  assert(verifyBudget(s.proof, r.amount, r.owner))
  assert(!verifyBudget(s.proof, r.amount + 1, r.owner))
  const other = samples[(i + 1) % samples.length]
  assert(!verifyBudget(s.proof, r.amount, other.intent.owner))
  const json = JSON.stringify(s)
  for (const addr of film.owners) if (addr !== r.owner) assert(!json.includes(addr))
  for (const term of ['"ceiling"', '"salt"', '"privateKey"', '"book"', '"receipts"', '"snapshots"'])
    assert(!json.includes(term))
  for (const sig of film.signatures)
    if (![s.approvalSignature, s.intentSignature].includes(sig)) assert(!json.includes(sig))
  const bad = (edit, stage) => {
    const copy = structuredClone(s)
    edit(copy)
    assert.throws(() => verifyDesk(copy), new RegExp(stage))
    negatives++
  }
  bad((c) => (c.secret = 1), "FORMAT")
  bad((c) => (c.intent.ceiling = 0), "FORMAT")
  bad((c) => c.intent.quantityBaseAtoms++, "INTENT")
  bad((c) => (c.intentSignature = other.intentSignature), "INTENT")
  bad((c) => (c.position = (c.position + 1) % samples.length), "INTENT")
  bad((c) => (c.approvalSignature = other.approvalSignature), "APPROVAL")
  bad((c) => c.allocation.quoteDebitAtoms++, "APPROVAL")
  bad((c) => c.batch.totalBaseAtoms++, "APPROVAL")
  bad((c) => (c.proof[1] = "0"), "GROTH16")
  bad((c) => (c.proof = other.proof), "GROTH16")
  bad((c) => (c.siblings[0][1] = c.batch.fillsHash), "BINDING")
  bad((c) => (c.proof[1] = "0" + c.proof[1]), "FORMAT")
}
console.log(
  samples.length +
    " signed desk proofs, " +
    negatives +
    " rejected copies, amount/owner binding and reader separation OK",
)

const demo = film.book.map((o, index) => ({ ...o, index, id: String(index), ceiling: 2500000e6 }))
const m = observe(demo, 0)
assert(!JSON.stringify(m).includes("ceiling"))
const points = simulate(m)
const budget = (cap) =>
  assess(
    points,
    demo.map((o, i) => (i ? o.ceiling : cap * 1e6)),
  )
assert.equal(budget(464400).best.qty, 768000000)
assert.equal(budget(464400).count, 64)
assert.equal(budget(464400).best.result.volume, 24e8)
assert.equal(budget(309600).best.result.volume, 228e7)
assert.equal(budget(1).best, null)
assert.throws(() => approvePlan(demo, demo, 0, 2500001e6), /CAP/)
assert.throws(() => approvePlan(demo, demo, 0, 1e6), /NO_PLAN/)
assert.throws(() => approvePlan(demo, m.orders.slice(1), 0, 1e6), /STALE/)
assert.equal(parseOrders(template).length, 3)
assert.equal(parseOrders(template.replace("buy,6,", "buy,0.00000001,"))[0].qty, 1)
for (const text of [
  template.replace("buy,6,", "buy,0.000000001,"),
  template.replace("66000", "65999"),
  template.replace("buy,6,", "buy,1e3,"),
  template.replace("buy,6,", "buy,=1+2,"),
  template.replace("buy,6,", "sell,6,"),
  template.replace("buy,6,", "buy,100.00000001,"),
  template.replace("300000", "0"),
  template.replace("side,", "name,side,"),
])
  assert.throws(() => parseOrders(text))

let state = 0x4cd18a
const rnd = (n) => {
  state = (Math.imul(state, 1664525) + 1013904223) >>> 0
  return state % n
}
let count = 0
for (let trial = 0; trial < 256; trial++) {
  const buys = 2 + rnd(3),
    sells = 1 + rnd(4)
  const orders = Array.from({ length: buys + sells }, (_, index) => ({
    id: "id" + index,
    index,
    side: +(index >= buys),
    qty: 1 + rnd(trial % 5 === 0 ? 80 : 1e9),
    limit: 610 + rnd(55),
    ceiling: (1 + rnd(850000)) * 1e6,
  }))
  const i = rnd(orders.length)
  const caps = orders.map((o) => o.ceiling)
  const candidates = simulate(observe(orders, i))
  count += candidates.length
  const { best } = assess(candidates, caps)
  const valid = []
  for (const p of candidates) {
    assert(p.qty > 0 && p.qty <= orders[i].qty)
    if (p.result.rows.every((row, j) => row.quote <= caps[j]) && p.result.rows[i].fill) valid.push(p)
  }
  if (!valid.length) {
    assert(!best)
    continue
  }
  const plan = approvePlan(orders, orders, i, caps[i])
  const replay = match(plan.book)
  assert.equal(replay.volume, Math.max(...valid.map((p) => p.result.volume)))
  assert.equal(
    plan.book[i].qty,
    Math.max(...valid.filter((p) => p.result.volume === replay.volume).map((p) => p.qty)),
  )
  assert.deepEqual(replay.legs, best.result.legs)
  for (const [j, o] of plan.book.entries()) {
    if (j !== i) assert.deepEqual(o, orders[j])
    assert.equal(o.limit, orders[j].limit)
    assert(o.ceiling <= orders[j].ceiling && replay.rows[j].quote <= o.ceiling)
  }
}
console.log("Planner OK across 256 seeded books and " + count + " candidate sizes. Strict CSV checks OK.")
