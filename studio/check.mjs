import { prepare, audit } from "./round.mjs"
import fs from "node:fs"
import assert from "node:assert/strict"
const demo = [
  [0, 6, 660],
  [0, 4, 650],
  [1, 8, 640],
].map(([side, q, limit]) => ({ side, qty: q * 1e8, limit, ceiling: 960000000000 }))
async function run() {
  if (process.argv[2]) {
    const packet = JSON.parse(fs.readFileSync(process.argv[2], "utf8"))
    const round = await audit(packet)
    console.log("Verified locally", round.batchHash)
    return
  }
  const r = await prepare(demo, console.log)
  assert.equal(r.result.volume, 8e8)
  await r.vote(2)
  await assert.rejects(r.execute("settle"))
  await r.vote(0)
  await r.vote(1)
  for (const mode of ["alter", "short", "settle", "replay"]) {
    const { receipt } = await r.execute(mode)
    console.log(mode, receipt.status, receipt.reason, receipt.innerTransfers, receipt.gas)
  }
  const report = JSON.stringify(r.report())
  assert(!report.includes("960000000000"))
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
