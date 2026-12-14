import { verifyDesk, deskSteps } from "./desk-proof.mjs"
export function downloadFile(name, content, type = "application/json") {
  const url = URL.createObjectURL(new Blob([content], { type }))
  const a = document.createElement("a")
  a.href = url
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 5000)
}
const short = (x) => x.slice(0, 10) + "…" + x.slice(-8)
const money = (v, d) => v.toLocaleString("en-US", { maximumFractionDigits: d })
const letters = "ABCDEFGH"
const seal = (hash) => {
  // Engraved pattern is a visual identifier only. Verification never reads it.
  const seed = parseInt(hash.slice(2, 8), 16)
  const k = 7 + (seed % 7)
  const layer = Array.from({ length: 55 }, (_, j) => {
    let d = ""
    for (let i = 0; i < 280; i++) {
      const a = (i * Math.PI * 2) / 280,
        r =
          52 +
          1.91 * j +
          (11 + 0.25 * j) * Math.cos(a * k + j * 0.109) +
          (7 + 0.18 * j) * Math.sin(a * 5 - j * 0.06)
      d += (i ? "L" : "M") + (r * Math.cos(a)).toFixed(1) + " " + (r * Math.sin(a)).toFixed(1)
    }
    return `<path d="${d}Z"/>`
  }).join("")
  return `<svg class="engrave" viewBox="-205 -205 410 410" aria-hidden="true" fill="none" stroke="currentColor" stroke-width=".85">${layer}</svg>`
}
const mark = `<svg viewBox="0 0 42 36" width="27" fill="currentColor" aria-hidden="true"><path d="M0 18 11 1H33L29.5 6.4H14L6.5 18 14 29.6H29.5L33 35H11Z"/><path d="M10.6 18 16 9.6H40.5L37 15H19L17.1 18 19 21H37L40.5 26.4H16Z"/></svg>`
const icon = `<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 10l4 4 8-9"/></svg>`
export function deskReader({ root, t, samples, source, prior = {}, remember = () => {} }) {
  let { index = 0, file = null, test = "", issue = "" } = prior
  if (index >= samples.length) index = 0
  let revision = 0
  const find = (id) => root.querySelector("#" + id)
  function render() {
    const original = file || samples[index]
    const packet = structuredClone(original)
    const passed = []
    let verdict = null,
      failed = issue
    if (!issue && packet) {
      if (test === "payment") packet.allocation[packet.intent.side ? "quoteCreditAtoms" : "quoteDebitAtoms"]++
      if (test === "proof") packet.proof[1] = "0"
      if (test === "peer") packet.siblings[0][1] = "0x" + "0".repeat(64)
      try {
        verdict = verifyDesk(packet, (step) => passed.push(step))
      } catch (e) {
        failed = deskSteps.includes(e.message) ? e.message : "FORMAT"
      }
    } else failed = issue || "FORMAT"
    const data = verdict || (test ? verifyDesk(original) : null)
    const valid = !!verdict
    const text = valid ? JSON.stringify(packet, null, 2) : ""
    const checksum = data?.intentDigest
    const btc = data ? money(data.fill / 1e8, 8) : "",
      usd = data ? money(data.amount / 1e6, 6) : ""
    const steps = [
      [
        t("凭证格式", "Document format"),
        "V2 · 31337",
        t("核对凭证格式、链 ID、字段及数值范围。", "Check the format, chain, fields and numeric bounds."),
      ],
      [
        t("交易意向签名", "Intent signature"),
        "EIP-712",
        t(
          "从签名恢复地址，核验这笔交易意向是否计入本批次的意向根。",
          "Recover the owner and check inclusion in the intent root.",
        ),
      ],
      [
        t("分配方案签名", "Allocation signature"),
        "EIP-712",
        t(
          "重算批次哈希，从签名恢复地址，核对本方是否签署了这份分配方案。",
          "Rebuild the batch hash and recover the signer of the precise allocation.",
        ),
      ],
      [
        t("收付金额", "Transfer arithmetic"),
        "tBTC / tUSDC",
        t(
          "核对买卖方向和限价，按代币的最小单位重算收付金额，未成交时也要核对。",
          "Reconcile the side, limit and multiplication in integer token units.",
        ),
      ],
      [
        t("限额证明", "Private ceiling"),
        "Groth16 · BN254",
        t(
          "使用内置验证密钥核验零知识证明。公开输入包括承诺值、成交额和签名方地址。",
          "Verify the proof against the pinned key, commitment, notional and owner.",
        ),
      ],
      [
        t("批次归属", "Evidence inclusion"),
        "Keccak-256",
        t(
          "重算本方证据摘要，再与其余各方的摘要按原顺序合并，核对整批交易的证据根。",
          "Reconstruct this proof’s evidence leaf and the ordered evidence root.",
        ),
      ],
    ]
    const chosen = file ? t("已导入", "Imported") : t("交易台 ", "Desk ") + letters[index]
    root.innerHTML = `<div class="head proofHead"><div class="line"><h1>${t("单方凭证", "Desk proof")}</h1>
      <span class="badge">${file ? t("本地文件", "Local file") : source}</span></div>
     <div class="line">${!file && samples.length > 1 ? `<select id="pickDesk" aria-label="${t("切换交易台", "Choose desk")}">${samples.map((p, k) => `<option value="${k}" ${k === index ? "selected" : ""}>${t("交易台 ", "Desk ") + letters[k]} · ${p.intent.side ? t("卖方", "Sell") : t("买方", "Buy")}</option>`).join("")}</select>` : ""}
     ${file || issue ? `<button id="original" class="btn">${source}</button>` : ""}
     <button class="btn" id="loadDesk">${t("打开单方凭证", "Open desk proof")}</button>
     <input id="deskInput" type="file" accept=".json" hidden>
     </div></div>
    <div class="prooflayout">
     <section class="issuance">
       ${
         data
           ? `<div class="paper ${test ? "copyTest" : ""}">
        ${seal(checksum)}
        <div class="paperline"><strong>${mark} CipherMesh</strong><span>CM / V2</span></div>
        <div class="owner">${t("签署方", "Signed by")} · ${data.side ? t("卖方", "Seller") : t("买方", "Buyer")} · ${chosen}</div>
        <div class="ownerKey">${short(data.owner)}</div>
        <div class="payRow">
          <div><span>${t("应付（已授权）", "Authorized debit")}</span><b>${data.side ? btc : usd} <em>${data.side ? "tBTC" : "tUSDC"}</em></b></div>
          <div><span>${t("应收（已授权）", "Authorized credit")}</span><b>${data.side ? usd : btc} <em>${data.side ? "tUSDC" : "tBTC"}</em></b></div>
        </div>
        <div class="ticketfoot"><div><span>${t("批次指纹", "Batch fingerprint")}</span><code>${short(data.batchHash)}</code></div><div class="strips" aria-hidden="true">${checksum
          .slice(2, 50)
          .split("")
          .map((v) => `<i style="width:${1 + (parseInt(v, 16) % 4)}px"></i>`)
          .join("")}</div></div>
        ${test ? `<div class="testTag">${t("此处显示原件 · 仅修改副本", "Original shown · Testing a copy")}</div>` : ""}
       </div>`
           : `<div class="blankPaper">${mark}<b>${t("文件未通过核验", "Unverified document")}</b><span>${t("核验通过后才会显示签名方及收付金额。", "Signer and amounts are hidden until verification succeeds.")}</span></div>`
       }
       <div class="ticketActions"><div><b>${valid ? t("可交由他人独立核验", "Ready for independent review") : t("导出已停用", "Export disabled")}</b>
       <small>${valid ? money(text.length / 1024, 2) + " KiB · " + t("仅含一方明细", "One desk disclosed") : t("仅可导出通过核验的凭证", "Only verified documents can be exported")}</small></div>
       <button id="saveDesk" class="primary" ${valid ? "" : "disabled"}>${t("导出单方凭证", "Save proof")}</button></div>
       <div class="disclosure">
        <div><b>${t("可见", "Shared")}</b><p>${t("本方地址、订单、收付金额、签名和限额证明，以及整批成交量、成交价和其他交易台的记录摘要。", "One desk’s address, order, transfers, signatures and proof, plus batch volume, price and peer digests.")}</p></div>
        <div><b>${t("未披露", "Omitted")}</b><p>${t("其他交易台的地址、订单和签名，以及各方的成交额上限、随机盐值和私钥。仍可能从汇总数据推断部分信息。", "Other desks’ addresses, orders and signatures, all caps, salts and keys. Aggregates can still reveal information.")}</p></div>
       </div>
       ${valid ? `<details class="proofData"><summary>${t("查看凭证原文", "Inspect JSON")}</summary><pre id="deskText"></pre></details>` : ""}
     </section>
     <section class="review">
      <div class="between panelHead"><h2>${t("离线核验", "Offline checks")}</h2><span class="mono">${passed.length} / 6</span></div>
      <div class="resultBand ${valid ? "good" : "bad"}" id="deskResult" role="status"><b>${valid ? t("授权核验通过", "Authorization verified") : t("凭证未通过核验", "Proof rejected")}</b>
        <p>${
          valid
            ? t(
                "此处仅核验本方授权和限额证明。要确认整批交易是否完成结算，还需复验完整回执。",
                "Verifies this authorization and limit proof. Full execution requires the complete receipt.",
              )
            : test === "payment"
              ? t(
                  "副本中的金额增加了 0.000001 tUSDC，与原签名对应的分配方案不符。",
                  "Added 0.000001 tUSDC to a copy. The signature no longer matches.",
                )
              : test === "proof"
                ? t(
                    "副本的证明坐标已更改，配对检验未通过。",
                    "Changed a proof coordinate. The pairing check failed.",
                  )
                : test === "peer"
                  ? t(
                      "替换另一交易台的证据摘要后，重算的证据根与原批次不符。",
                      "Replacing one peer digest changed the evidence root.",
                    )
                  : t(
                      "请选择同版本导出的单方凭证（JSON），大小不超过 32 KiB。",
                      "Use a desk proof from this build, up to 32 KiB.",
                    )
        }</p></div>
       <div class="verifyRows">${steps
         .map(([name, tech, note], k) => {
           const ok = passed.includes(deskSteps[k]),
             bad = failed === deskSteps[k]
           return `<details class="${ok ? "passRow" : bad ? "failRow" : "waitRow"}" ${bad ? "open" : ""}>
             <summary><span class="checkIcon">${ok ? icon : bad ? "×" : "–"}</span><b>${name}</b><small>${tech}</small></summary><p>${note}</p></details>`
         })
         .join("")}</div>
       ${
         data
           ? `<div class="tests"><h3>${t("测试篡改检测", "Challenge the proof")}</h3>
         <p>${t("改动副本中的一项数据，看看哪一步核验会失败。", "Change one field in a copy and see which check fails.")}</p>
         <div>${[
            ["payment", t("改金额", "Amount")],
           ["proof", t("改证明", "Proof")],
           ["peer", t("换摘要", "Digest")],
         ]
           .map(
             ([key, v]) =>
               `<button class="btn" data-break="${key}" aria-pressed="${key === test}">${v}</button>`,
           )
           .join("")}
          ${test ? `<button id="restore" class="btn">${t("还原", "Restore")}</button>` : ""}</div></div>`
           : ""
       }
       <small class="deskDisclaimer">${t("本记录使用测试资产，成交额上限由各方自行设定。核验签名时的记录无法确认各方的真实身份、资信或账户余额。", "Test assets and self-declared limits. This historical record does not establish identity, credit or live balances.")}</small>
     </section>
    </div>`
    if (valid) find("deskText").textContent = text
    find("saveDesk").onclick = () => {
      if (valid) downloadFile("CipherMesh-" + data.owner.slice(2, 10) + ".desk.json", text)
    }
    find("loadDesk").onclick = () => find("deskInput").click()
    find("deskInput").onchange = (e) => read(e.target.files[0])
    if (find("original"))
      find("original").onclick = () => {
        file = null
        issue = test = ""
        render()
      }
    if (find("pickDesk"))
      find("pickDesk").onchange = (e) => {
        index = +e.target.value
        test = issue = ""
        render()
      }
    for (const button of root.querySelectorAll("[data-break]"))
      button.onclick = () => {
        test = test === button.dataset.break ? "" : button.dataset.break
        render()
        if (matchMedia("(max-width:840px)").matches) find("deskResult").scrollIntoView({ block: "nearest" })
      }
    if (find("restore"))
      find("restore").onclick = () => {
        test = ""
        render()
      }
    root.ondragover = (e) => e.preventDefault()
    root.ondrop = (e) => {
      e.preventDefault()
      read(e.dataTransfer.files[0])
    }
    remember({ file, index, test, issue })
  }
  async function read(f) {
    if (!f) return
    const r = ++revision
    let next = null
    try {
      if (f.size > 32768) throw Error()
      next = JSON.parse(await f.text())
      verifyDesk(next)
    } catch (e) {
      if (r !== revision) return
      issue = deskSteps.includes(e.message) ? e.message : "FORMAT"
      file = null
      test = ""
      render()
      return
    }
    if (r !== revision) return
    file = next
    issue = test = ""
    render()
  }
  render()
  return () => {
    revision++
    root.ondrop = root.ondragover = null
  }
}
