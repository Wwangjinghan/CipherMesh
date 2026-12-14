import { prepare, audit } from "./round.mjs"
import { verifyDesk } from "./desk-proof.mjs"
import fs from "node:fs"
import assert from "node:assert/strict"
const demo = [
  [0, 6, 660],
  [0, 4, 650],
  [1, 8, 640],
].map(([side, q, limit]) => ({ side, qty: q * 1e8, limit, ceiling: 960000000000 }))
async function run() {
  if (process.argv[2] === "--extract") {
    const original = JSON.parse(fs.readFileSync(process.argv[3], "utf8"))
    const filmed = original.keyId === JSON.parse(fs.readFileSync("build/desk-spec.json")).keyId
    const full = filmed ? await audit(original) : await prepare(demo)
    if (!filmed) {
      for (let i = 0; i < demo.length; i++) await full.vote(i)
      await full.execute("settle")
    }
    // The read-only HTML gets one desk from the scenario film, never its book.
    const scenario = filmed
      ? await audit(JSON.parse(fs.readFileSync("showcase/CipherMesh-case.json", "utf8")))
      : full
    const ticket = scenario.disclose(0)
    if (filmed)
      assert.deepEqual(ticket, JSON.parse(fs.readFileSync("showcase/CipherMesh-case.desk.json", "utf8")))
    verifyDesk(ticket)
    fs.writeFileSync(process.argv[4], JSON.stringify(ticket, null, 2))
    fs.writeFileSync(
      "build/samples.json",
      JSON.stringify({ filmed, samples: full.result.rows.map((_, i) => full.disclose(i)) }),
    )
    return
  }
  if (process.argv[2]) {
    const packet = JSON.parse(fs.readFileSync(process.argv[2], "utf8"))
    if (packet.version === "ciphermesh:desk:1") {
      const { owner, batchHash } = verifyDesk(packet)
      console.log("Verified desk authorization and budget proof", owner, batchHash)
      return
    }
    const round = await audit(packet)
    console.log("Verified locally", round.batchHash)
    return
  }
  const r = await prepare(demo, console.log)
  assert.equal(r.result.volume, 8e8)
  await r.vote(2)
  assert.throws(() => r.disclose(2), /UNSETTLED/)
  await assert.rejects(r.execute("settle"))
  await r.vote(0)
  await r.vote(1)
  for (const mode of ["alter", "short", "settle", "replay"]) {
    const { receipt } = await r.execute(mode)
    console.log(mode, receipt.status, receipt.reason, receipt.innerTransfers, receipt.gas)
  }
  const report = JSON.stringify(r.report())
  const full = JSON.parse(report)
  for (const i of [0, 1, 2]) {
    const ticket = r.disclose(i)
    const checked = verifyDesk(ticket)
    assert.equal(checked.owner, full.owners[i + 2])
    assert.equal(checked.amount, r.result.rows[i].quote)
    assert.equal(checked.batchHash, full.batchHash)
    for (const owner of full.owners.filter((a) => a !== checked.owner))
      assert(!JSON.stringify(ticket).includes(owner))
  }
  assert.deepEqual(
    (await audit(Object.fromEntries(Object.entries(full).reverse()))).disclose(0),
    r.disclose(0),
  )
  await assert.rejects(audit({ ...full, extra: 0 }), /REPORT/)
  // An address ending in 0x96 followed by ABI zero padding can match a
  // decimal substring. Inspect keys, whole values and actual ABI words.
  const cap = demo[0].ceiling
  const encodedCap = BigInt(cap).toString(16).padStart(64, "0")
  function assertRedacted(value) {
    if (value && typeof value === "object") {
      for (const [key, child] of Object.entries(value)) {
        assert(!/ceiling|privateKey|salt/i.test(key), key)
        assertRedacted(child)
      }
    } else {
      assert.notEqual(String(value), String(cap))
      if (typeof value === "string" && value.startsWith("0x"))
        assert(!value.toLowerCase().includes(encodedCap))
    }
  }
  assert.deepEqual(
    full.book,
    demo.map(({ side, qty, limit }) => ({ side, qty, limit })),
  )
  assertRedacted(full)
  assertRedacted({ log: "0x96" + "0".repeat(64) })
  assert.throws(() => assertRedacted({ hidden: cap }))
  assert.throws(() => assertRedacted({ hidden: "0x" + encodedCap }))
  fs.writeFileSync("build/example.json", report)
  await audit(JSON.parse(report))
  const bad = JSON.parse(report)
  bad.proofs[0][1] = "0"
  await assert.rejects(audit(bad), /GROTH16/)
  const badReport = JSON.parse(report)
  badReport.snapshots[1].after[0].usd++
  await assert.rejects(audit(badReport), /REPORT/)
  console.log("Verified original, rejected changed proof and receipt")
}
run()
  .then(() => process.exit(0))
  .catch((e) => {
    console.error(e)
    process.exit(1)
  })
