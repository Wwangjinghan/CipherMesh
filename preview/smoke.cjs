// Run with playwright-core and ethers installed in the test environment.
const {chromium} = require("playwright-core")
const {verifyTypedData} = require("ethers")
const {pathToFileURL} = require("node:url")
const assert = require("node:assert/strict")
const fs = require("node:fs/promises")
const check = require("./verify.cjs")

async function run(){
  const browser = await chromium.launch({channel: process.env.CHANNEL || "msedge"})
  try {
    const page = await browser.newPage({offline:true, viewport:{width:1366,height:850}})
    page.setDefaultTimeout(3000)
    const errors = []
    page.on("pageerror", e=>{errors.push(e);console.error(e)})
    await page.goto(pathToFileURL(process.argv[2]).href)
    assert.equal(await page.textContent("#total"),"516,000")
    if(process.argv[3]) await page.screenshot({path:process.argv[3]})
    for(let i=1;i<=12;i++){
      await page.fill("#size",String(i))
      await page.click("#sign")
      assert.match(await page.textContent("#status"),/^3 /)
      await page.click("#change")
      assert.match(await page.textContent("#status"),/^2 /)
      if(i===8){
        const download = page.waitForEvent("download")
        await page.click("#save")
        const packet = JSON.parse(await fs.readFile(await (await download).path(),"utf8"))
        const verify = msg => verifyTypedData(packet.domain,packet.types,msg.candidate,msg.signature) === msg.original.owner
        assert.deepEqual(packet.approvals.map(verify),[false,true,true])
        packet.approvals[0].valid = true
        assert.deepEqual(check(packet),[false,true,true])
        packet.approvals[0].candidate.quoteDebitAtoms--
        assert.deepEqual(check(packet),[true,true,true])
        packet.replay.volume++
        assert.throws(()=>check(packet))
      }
      await page.click("#change")
      assert.match(await page.textContent("#status"),/^3 /)
      await page.selectOption("#price","670")
      assert(await page.isDisabled("#sign"))
      assert(await page.isDisabled("#save"))
      await page.selectOption("#price","640")
    }
    await page.click("#reset")
    await page.click("#lang")
    await page.setViewportSize({width:375,height:812})
    await page.click("#sign")
    await page.click("#change")
    assert.match(await page.textContent("#status"),/2 .*签名/)
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    assert.deepEqual(errors,[])
    console.log("OK: 24 cases, restore, export verification, mobile Chinese")
  }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})
