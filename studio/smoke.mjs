import { chromium } from "playwright-core"
import { pathToFileURL } from "node:url"
import assert from "node:assert/strict"
import fs from "node:fs/promises"
const browser = await chromium.launch({ channel: process.env.CHANNEL || "msedge" })
const page = await browser.newPage({ offline: true, viewport: { width: 1440, height: 970 } })
const errors = []
page.on("pageerror", (e) => {
  errors.push(e)
  console.error(e.message, e.stack?.slice(0, 400))
})
page.on("console", (m) => {
  if (m.type() === "error") {
    errors.push(m.text())
    console.log(m.text().slice(0, 500))
  }
})
const go = async (k) =>
  page
    .locator('[data-go="' + k + '"]:visible')
    .first()
    .click()
const snap = async (name) => {
  await page.screenshot({ path: "build/" + name + ".png" })
}
page.setDefaultTimeout(18000)
try {
  await page.goto(pathToFileURL("dist/CipherMesh.html").href)
  await page.waitForTimeout(450)
  await snap("start")
  await go("graph:1")
  assert((await page.locator(".ribbon").count()) >= 3)
  await snap("allocation")
  await go("graph:0")
  await page.locator("#plot").hover()
  assert(await page.locator("#values").isVisible())
  await page.mouse.move(0, 0)
  assert.equal(errors.length, 0)
  await go("auto")
  await page.locator("#trace.fail").waitFor({ timeout: 45000 })
  await page.waitForTimeout(950)
  await snap("rollback")
  await page.locator('[data-go="export"]:enabled').first().waitFor({ timeout: 45000 })
  await snap("end")
  const download = page.waitForEvent("download")
  await go("export")
  await (await download).saveAs("build/receipt.json")
  const p = JSON.parse(await fs.readFile("build/receipt.json", "utf8"))
  assert.deepEqual(p.steps, ["alter", "short", "settle", "replay"])
  console.log(
    "OK",
    p.snapshots.map((s) => [s.mode, s.receipt.reason, s.receipt.innerTransfers]),
    p.receipts.length,
  )
  await go("audit")
  await page.locator('[data-go="tamper"]').waitFor()
  await go("tamper")
  await page.locator("#verify .bad").waitFor()
  await go("view:0")
  await page.setViewportSize({ width: 390, height: 844 })
  await snap("mobile")
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await page.setViewportSize({ width: 1320, height: 880 })
  await page.click("#lang")
  await page.selectOption("#scenario", "3")
  assert(await page.locator("#rail .bad").isVisible())
  await go("edit")
  await page.fill("#f0_2", "600000")
  await page.fill("#f2_0", "7.14356")
  await go("apply")
  await go("prove")
  await page.locator('[data-go="all"]:enabled').waitFor()
  await go("desk:0")
  await go("vote:0")
  await page.locator('[data-go="all"]:enabled').waitFor()
  await go("desk:1")
  await go("reject")
  assert(await page.locator('[data-go="prove"]').isVisible())
  await page.selectOption("#scenario", "4")
  assert(await page.locator("#rail .bad").isVisible())
  await page.selectOption("#scenario", "2")
  await go("prove")
  await page.locator('[data-go="all"]:enabled').waitFor({ timeout: 40000 })
  await go("all")
  await page.locator('[data-go="settle"]:enabled').waitFor()
  await go("short")
  await page.locator('[data-go="settle"]:enabled').waitFor()
  await go("settle")
  await page.locator('[data-go="export"]:enabled').first().waitFor()
  await snap("eight")
  await go("view:1")
  await go("sample")
  await page.locator('[data-go="tamper"]').waitFor()
  await page.setInputFiles("#file", "build/receipt.json")
  await page.locator("#verify").getByText(p.batchHash, { exact: true }).waitFor()
  await page.locator('[data-go="tamper"]').waitFor()
  console.log("OK: manual, custom, decline, eight desks, receipt file")
  assert.equal(errors.length, 0)
} finally {
  console.log((await page.locator("body").innerText()).slice(0, 450))
  await browser.close()
}
