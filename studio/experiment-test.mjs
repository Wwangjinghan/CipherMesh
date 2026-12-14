import assert from "node:assert/strict"
import fs from "node:fs"
import { audit } from "./round.mjs"
import { runExperiment } from "./experiment.mjs"
import { verifyDesk } from "./desk-proof.mjs"

for (const n of [0, 11, 3.1, "1"]) await assert.rejects(runExperiment(n), /POSITION/)
const original = JSON.parse(fs.readFileSync("showcase/CipherMesh-receipt.json"))
await audit(original)
const batches = new Set()
for (let n = 1; n <= 10; n++) {
  const p = await runExperiment(n)
  const [failure, retry, duplicate] = p.snapshots
  assert.equal(failure.mode, "short-" + n)
  const actual = failure.receipt.trace
  assert.equal(actual.length, n)
  const full = retry.receipt.trace
  assert.equal(full.length, 10)
  assert.deepEqual(actual.slice(0, -1), full.slice(0, n - 1))
  assert.deepEqual(actual.at(-1), { ...full[n - 1], ok: false })
  const { from, asset } = actual.at(-1)
  const prior = actual.filter((x) => x.from === from && x.asset === asset)
  const field = asset === "tBTC" ? "btcAllowance" : "usdAllowance"
  assert.equal(
    failure.before.find((row) => row.account === from)[field],
    prior.reduce((v, x) => v + x.amount, 0) - 1,
  )
  assert.deepEqual(failure.after, failure.before)
  assert.deepEqual(failure.receipt.logs, [])
  assert.equal(retry.receipt.status, 1)
  assert.equal(duplicate.receipt.reason, "BatchReplay")
  assert.deepEqual(duplicate.before, duplicate.after)
  assert.deepEqual(duplicate.receipt.trace, [])
  const replayed = await audit(p)
  assert.equal(verifyDesk(replayed.disclose(0)).batchHash, p.batchHash)
  batches.add(p.batchHash)
  if (n === 3) {
    for (const invalid of ["short-03", "short-0", "short-11", "short-2"]) {
      const suspect = structuredClone(p)
      suspect.steps[0] = invalid
      await assert.rejects(audit(suspect))
    }
  }
  console.log(
    n,
    asset,
    failure.receipt.innerTransfers,
    "reverted. Retry, replay protection and independent recheck OK.",
  )
}
assert.equal(batches.size, 10)
console.log("All transfer positions verified with fresh identities.")
