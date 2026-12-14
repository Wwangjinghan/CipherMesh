import { chromium } from "playwright-core"
import { pathToFileURL } from "node:url"
import assert from "node:assert/strict"
import fs from "node:fs/promises"
import { template } from "./planner.mjs"
const browser = await chromium.launch({ channel: process.env.CHANNEL || "msedge" })
const page = await browser.newPage({ offline: true, viewport: { width: 1440, height: 970 } })
page.setDefaultTimeout(10000)
const errors = []
page.on("pageerror", (e) => {
  errors.push(e)
  console.error(e)
})
page.on("request", (r) => {
  if (/^https?:/.test(r.url())) errors.push(r.url())
})
const go = (k) => page.locator(`[data-go="${k}"]:visible`).first().click()
const studio = pathToFileURL("dist/CipherMesh.html").href
const shot = async (name) => {
  await page.mouse.move(1, 1)
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: "build/" + name + ".png", animations: "disabled" })
}
const assertFit = async () =>
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
const challenge = async (key) => {
  await page.click(`[data-break="${key}"]`)
  await page.waitForSelector("#deskResult.bad")
  const expected = { payment: 2, proof: 4, peer: 5 }[key]
  assert.equal(await page.locator(".passRow").count(), expected)
  assert(await page.isDisabled("#saveDesk"))
  await page.click("#restore")
  await page.waitForSelector("#deskResult.good")
}
const save = async (id) => {
  const wait = page.waitForEvent("download")
  await page.click("#saveDesk")
  const dl = await wait
  await dl.saveAs("build/" + id + ".json")
  return JSON.parse(await fs.readFile("build/" + id + ".json", "utf8"))
}
try {
  await page.goto(studio + "#lab")
  await page.waitForSelector("#curve svg")
  await shot("scenario")
  assert.equal(await page.locator("html").getAttribute("lang"), "zh-CN")
  assert.match(await page.innerText("#target"), /交易台 A/)
  assert.match(await page.innerText("#scenarioPane"), /成交额上限/)
  assert.doesNotMatch(await page.innerText("#scenarioPane"), /机构|交割|Research|Supervisor/)
  assert.match(await page.innerText("#impact"), /64 \/ 100/)
  assert.match(await page.innerText("#suggest"), /7\.68/)
  await page.locator("#curve").press("ArrowLeft")
  assert.match(await page.innerText("#pointText"), /7\.56/)
  await page.click('[data-pct="50"]')
  assert.match(await page.innerText("#impact"), /22\.8/)
  await page.fill("#ceiling", "1")
  assert(await page.isDisabled("#accept"))
  await page.click('[data-pct="75"]')
  await page.click("#accept")
  assert.match(await page.innerText("#table"), /7\.68/)
  await go("view:3")
  await page.waitForSelector("#deskResult.good")
  await shot("proof")
  assert.match(await page.innerText("#deskResult"), /本方授权和限额证明/)
  assert.match(await page.innerText("#deskResult"), /完整回执/)
  await challenge("payment")
  await challenge("proof")
  await challenge("peer")
  await page.selectOption("#pickDesk", "4")
  const seller = await save("seller")
  assert.equal(seller.intent.side, 1)
  await page.goto(pathToFileURL("dist/CipherMesh-Verify.html").href)
  await page.waitForSelector("#deskResult.good")
  await page.setInputFiles("#deskInput", "build/seller.json")
  await page.waitForSelector("#original")
  await page.waitForSelector("#deskResult.good")
  assert.deepEqual(await save("seller-reexport"), seller)
  await page.click("#lang")
  await shot("reader")
  assert.match(await page.innerText("#deskResult"), /Authorization verified/)
  await page.click("#lang")
  assert.match(await page.innerText("#deskResult"), /授权核验通过/)
  assert.deepEqual(await save("seller-after-switch"), seller)
  await page.click("#lang")
  await challenge("peer")
  await page.setInputFiles("#deskInput", {
    name: "bad.json",
    mimeType: "application/json",
    buffer: Buffer.from('{"owner":"<b>untrusted</b>"}'),
  })
  await page.waitForSelector("#deskResult.bad")
  assert(!(await page.innerText("body")).includes("untrusted"))
  assert(!(await page.locator(".ownerKey").count()))
  await page.goto(studio + "?lang=en#lab")
  await page.waitForSelector("#curve svg")
  await shot("scenario-en")
  await go("csv")
  const csv = (data) =>
    page.setInputFiles("#csvInput", { name: "pilot.csv", mimeType: "text/csv", buffer: Buffer.from(data) })
  await csv("wrong header")
  await page.waitForSelector("#csvProblem:not(:empty)")
  await csv(template)
  await go("apply")
  assert(await page.isVisible("#rail .bad"))
  await page.locator('#rail [data-go="view:2"]').click()
  await page.click("#accept")
  await go("prove")
  await page.waitForSelector('[data-go="all"]:enabled', { timeout: 45000 })
  await go("all")
  await page.waitForSelector('[data-go="settle"]:enabled')
  await go("settle")
  await page.waitForSelector('[data-go="export"]:enabled')
  await go("view:3")
  const custom = await save("custom")
  assert.equal(custom.siblings.length, 2)
  await go("view:1")
  await go("verify")
  await page.waitForSelector('[data-go="extract"]', { timeout: 30000 })
  // Changing locale after verification must update the result without losing the audited batch.
  await page.click("#lang")
  assert.match(await page.innerText("#verify"), /复验通过/)
  assert.doesNotMatch(await page.innerText("#verify"), /Verified\./)
  await page.click("#lang")
  assert.match(await page.innerText("#verify"), /Verified\./)
  await go("extract")
  assert.deepEqual(await save("extracted"), custom)
  for (const lang of ["zh", "en"]) {
    for (const width of [390, 320, 768]) {
      await page.setViewportSize({ width, height: 844 })
      await page.goto(studio + "?lang=" + lang + "&test=" + width + "#lab")
      await page.waitForSelector("#curve svg")
      await assertFit()
      if (width === 390) await shot("scenario-mobile-" + lang)
      await go("view:3")
      await assertFit()
      if (width === 390) await shot("proof-mobile-" + lang)
      await go("view:0")
      await assertFit()
    }
  }
  assert.deepEqual(errors, [])
  console.log(
    "Offline scenarios, CSV import, reauthorization, desk proofs, reader, extraction and 320/390/768 layouts passed",
  )
} finally {
  await browser.close()
}
