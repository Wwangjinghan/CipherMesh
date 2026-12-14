import { runExperiment } from "./experiment.mjs"
import { verifyDesk } from "./desk-proof.mjs"
import { audit } from "./round.mjs"
import { downloadFile } from "./desk-ui.mjs"

const desk = (i) => "ABCDEFGH"[i]
const number = (v, digits = 8) => v.toLocaleString("en-US", { maximumFractionDigits: digits })
const money = ({ asset, amount }) => number(amount / (asset === "tBTC" ? 1e8 : 1e6)) + " " + asset
const short = (key) => key.slice(0, 10) + "…" + key.slice(-6)
const icon = (d) =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="${d}"/></svg>`
const saveIcon = icon("M5 3h11l4 4v14H4V3h1ZM8 3v6h8V3M8 21v-7h8v7")
const redoIcon = icon("M4 12a8 8 0 1 1 2.3 5.7M4 5v7h7")
const labIcon = icon("M9 3h6M10 3v6L4 19q0 2 2 2h12q2 0 2-2L14 9V3M7 14h10")

// The five ribbons represent pairs of transfers from the successful attempt.
// A failed attempt has only a prefix of this trace. Never draw the suffix as executed.
function diagram(root, packet, phase, focus, t) {
  const all = packet.snapshots[1].receipt.trace
  const current = packet.snapshots[phase].receipt.trace
  const ids = packet.owners.slice(2)
  const pairs = all.filter((_, i) => !(i % 2))
  const bids = [...new Set(pairs.map((row) => row.from))]
  const asks = [...new Set(pairs.map((row) => row.to))].reverse()
  const h = 288,
    w = 560
  const y = (i) => 48 + i * 96
  const ratio = 64 / (all.filter((r) => r.asset === "tBTC").reduce((sum, r) => sum + r.amount, 0) / 3)
  const active = current[focus]
  const side = (keys, buy) =>
    keys
      .map((id) => {
        const qty = all
          .filter((r) => r.asset === "tBTC" && (buy ? r.to : r.from) === id)
          .reduce((sum, row) => sum + row.amount, 0)
        const strong = active && [active.from, active.to].includes(id)
        return `<div class="${strong ? "lit" : ""}"><b>${desk(ids.indexOf(id))}</b><span>${number(qty / 1e8)}</span></div>`
      })
      .join("")
  const offsets = new Map(ids.map((id) => [id, 0]))
  const shadow = [],
    foreground = []
  pairs.forEach(({ from, to }, i) => {
    const qty = all[2 * i + 1].amount
    const width = Math.max(2.6, qty * ratio)
    const top = (key, side, field) => {
      const group = pairs.reduce(
        (s, v, j) => (v[field] === key ? s + Math.max(2.6, all[2 * j + 1].amount * ratio) : s),
        0,
      )
      const gap = offsets.get(key)
      offsets.set(key, gap + width)
      return y(side.indexOf(key)) - group / 2 + gap + width / 2
    }
    const a = top(from, bids, "from"),
      b = top(to, asks, "to")
    const path = `M0 ${a}C240 ${a} 320 ${b} ${w} ${b}`
    const selected = active && Math.floor(focus / 2) === i
    const left = current[2 * i],
      right = current[2 * i + 1]
    const color = !left ? "#506180" : !left.ok || !right?.ok ? "#ff8965" : phase === 1 ? "#59dfc6" : "#6996ff"
    const lines = Math.max(2, Math.round(width / 3))
    let threads = ""
    for (let k = 0; k < lines; k++) {
      const shift = width * ((k + 0.5) / lines - 0.5)
      threads += `<path transform="translate(0 ${shift})" d="${path}"/>`
    }
    const layer = `<g fill="none" stroke="${color}" opacity="${selected ? 1 : left?.ok ? 0.85 : 0.45}">
      <path d="${path}" stroke="#090f1b" stroke-width="${width + 2}"/><path d="${path}" stroke-width="${width}" stroke-opacity=".18"/>
      <g stroke-width=".92">${threads}</g></g>`
    if (selected) foreground.push(layer)
    else shadow.push(layer)
    if (selected)
      foreground.push(`<path fill="none" stroke="${color}" stroke-width="1.5" d="${path}"/>
      <path class="ex-pulse" style="animation-direction:${focus % 2 ? "reverse" : "normal"}" d="${path}" pathLength="100" stroke-dasharray="2 8" stroke-width="3" stroke="#fff" stroke-linecap="round" fill="none"/>`)
  })
  root.innerHTML = `<div class="ex-map-label"><span>${t("买方", "Buyers")}</span><span>${t("拟成交量", "Matched size")} · tBTC</span><span>${t("卖方", "Sellers")}</span></div>
    <div class="ex-map"><div class="ex-side">${side(bids, true)}</div>
    <svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">${shadow.join("")}${foreground.join("")}</svg>
    <div class="ex-side">${side(asks, false)}</div></div>`
}

export function experimentPanel(root, sample, text, standalone) {
  let checked = null,
    selected = 0
  let packet = sample,
    phase = 0,
    focus = 9,
    requested = 10,
    operation = null,
    status = "",
    passed = false
  const t = (cn, en) => text(cn, en)
  const $ = (id) => root.querySelector("#ex-" + id)
  const current = () => packet.snapshots[phase]
  const lastFault = () => packet.snapshots[0].receipt.trace.length
  const hash = () => packet.batchHash
  const actions = () => [
    t("授权不足", "Short allowance"),
    t("补足授权", "Restored"),
    t("重复提交", "Resubmitted"),
  ]
  function mount() {
    root.innerHTML = `${
      standalone
        ? `<div class="ex-intro"><h1>${t("结算实验", "Settlement lab")}</h1>
    <p>${t("选择一笔转账，让可用授权恰好少一个最小单位。观察整批交易在失败、重试与重复提交时的余额变化。", "Choose a transfer and leave its allowance one token unit short. Inspect what survives a failure, a retry and a duplicate.")}</p></div>`
        : ""
    }
    <div class="ex-head"><div><strong id="ex-source"></strong><code id="ex-key"></code></div>
      <div class="ex-tabs" role="group" aria-label="${t("提交结果", "Attempt")}">${actions()
        .map((a, i) => `<button data-phase="${i}">${a}</button>`)
        .join("")}</div>
    </div>
    <div class="ex-grid">
    <div class="ex-visual"><div id="ex-diagram"></div>
      <div id="ex-steps" aria-label="${t("逐笔查看转账", "Inspect transfers")}" role="group"></div>
      <div id="ex-detail"></div>
    </div>
    <div class="ex-outcome"><div id="ex-summary"></div><div class="ex-test">
    <label for="ex-position">${t("指定失败位置", "Fail transfer")}<strong id="ex-pos"></strong></label>
    <input type="range" min="1" max="10" value="${requested}" step="1" id="ex-position"/>
    <button id="ex-run">${labIcon}<span></span></button>
    <p>${t("每次运行都会在本机新建批次，生成临时密钥、限额证明和签名。交易台之间的转账顺序可能变化。", "Each run uses fresh local keys, proofs and signatures. Transfer ordering may change.")}</p>
    </div></div>
    </div>
    <div class="ex-actions">
      <span id="ex-status" role="status"></span>
      <div><button id="ex-verify">${redoIcon}${t("独立复验", "Re-execute")}</button>
      <button id="ex-download">${saveIcon}${t("下载完整回执", "Save full receipt")}</button>
      <button id="ex-reset">${t("载入原示例", "Load example")}</button></div>
    </div>
    <div id="ex-share" hidden>
      <div><strong>${t("单独出示一个交易台的授权", "Share one desk’s authorization")}</strong>
      <p>${t("单方凭证含本方明细、整批成交量、价格与各方摘要。完整回执含所有订单。", "The proof contains this desk’s details, batch size, price and peer digests. A full receipt includes all orders.")}</p></div>
      <div class="ex-picker" role="group" aria-label="${t("选择要披露的交易台", "Select a desk to disclose")}">${packet.book.map((_, i) => `<button data-pick="${i}">${desk(i)}</button>`).join("")}</div>
      <button id="ex-save"></button>
    </div>
    <details class="ex-balances"><summary>${t("核对各方余额与合约记录", "Balances and contract record")}</summary>
      <div id="ex-ledger"></div></details>`
    $("position").oninput = (e) => {
      requested = Number(e.target.value)
      updateRequest()
    }
    root.querySelectorAll("[data-pick]").forEach(
      (b, i) =>
        (b.onclick = () => {
          selected = i
          showShare()
        }),
    )
    $("save").onclick = () => {
      if (operation || !checked || checked.batchHash !== hash()) return
      try {
        const single = checked.disclose(selected)
        const verified = verifyDesk(single)
        if (verified.batchHash !== hash() || verified.owner !== packet.owners[selected + 2])
          throw Error("BINDING")
        downloadFile(
          "CipherMesh-" + hash().slice(2, 12) + "-" + desk(selected) + ".desk.json",
          JSON.stringify(single, null, 2),
        )
      } catch {
        status = t("单方授权核验未通过，已停止导出。", "Desk verification failed. Export stopped.")
        passed = false
        checked = null
        controls()
      }
    }
    $("run").onclick = () => perform("run")
    $("verify").onclick = () => perform("verify")
    $("download").onclick = () =>
      downloadFile("CipherMesh-" + hash().slice(2, 12) + ".json", JSON.stringify(packet, null, 2))
    $("reset").onclick = () => {
      packet = sample
      checked = null
      selected = 0
      status = ""
      passed = false
      requested = 10
      $("position").value = 10
      setPhase(0)
    }
    root.querySelectorAll("[data-phase]").forEach((b, i) => (b.onclick = () => setPhase(i)))
    paint()
  }
  function updateRequest() {
    $("pos").textContent = t("第 " + requested + " 笔", requested + " / 10")
    $("position").setAttribute("aria-valuetext", $("pos").textContent)
    $("run").querySelector("span").textContent =
      operation === "run" ? t("正在执行…", "Executing…") : t("运行新批次", "Run fresh batch")
  }
  function setPhase(i) {
    phase = i
    focus = phase === 2 ? -1 : lastFault() - 1
    paint()
  }
  function paint() {
    const snap = current(),
      r = snap.receipt
    const count = r.trace.length
    const n = lastFault()
    const settled = r.status === 1
    const kept = settled ? r.innerTransfers : 0
    const untouched = snap.before.every((a, i) => a.btc === snap.after[i].btc && a.usd === snap.after[i].usd)
    const totals = packet.snapshots[1].receipt.trace
    const shortAsset = packet.snapshots[0].receipt.trace.at(-1).asset
    const increment = shortAsset === "tBTC" ? "0.00000001 tBTC" : "0.000001 tUSDC"
    $("source").textContent =
      packet === sample ? t("录制样本", "Recorded batch") : t("本机生成", "Generated locally")
    $("key").textContent = short(hash())
    $("key").title = hash()
    root.querySelectorAll("[data-phase]").forEach((b, i) => b.setAttribute("aria-pressed", phase === i))
    const reason = [
      t(
        `第 ${n} 笔转账时，可用授权还差 ${increment}。` +
          (n > 1 ? `此前 ${n - 1} 笔转账全部回滚。` : "首笔即失败，后续转账均未执行。"),
        `Transfer ${n} was short by ${increment}. ` +
          (n > 1 ? `All ${n - 1} earlier transfers reverted.` : "No later transfer ran."),
      ),
      t(
        `补足授权后，全部 ${count} 笔转账在同一笔合约交易中生效。结算合约未留存代币。`,
        `All ${count} transfers settled in one transaction after restoring the allowance. The contract retained no tokens.`,
      ),
      t(
        "合约在转账前识别出已结算的批次，拒绝了重复提交。",
        "The contract recognized the settled batch and rejected the duplicate before any transfers ran.",
      ),
    ][phase]
    const verdict = [t("整批回滚", "Reverted"), t("整批结算", "Settled"), t("拒绝重放", "Rejected")][phase]
    $("summary").innerHTML =
      `<div class="ex-num">${kept}<span> / ${totals.length}</span><b>${t("笔生效", "settled")}</b></div>
      <h2 class="ex-v${phase}">${verdict}</h2><p>${reason}</p>`
    $("steps").innerHTML = totals
      .map((row, i) => {
        const tx = r.trace[i]
        const kind = tx ? (tx.ok ? (settled ? "posted" : "reverted") : "failed") : "skipped"
        return `<button data-step="${i}" class="${kind}" ${!tx ? "disabled" : ""}
        aria-label="${t("第 " + (i + 1) + " 笔转账", "Transfer " + (i + 1))}">${String(i + 1).padStart(2, "0")}</button>`
      })
      .join("")
    root.querySelectorAll("[data-step]").forEach(
      (b, i) =>
        (b.onclick = () => {
          focus = i
          inspect()
        }),
    )
    const delta = (value, scale) => (value > 0 ? "+" : "") + number(value / scale)
    const rows = snap.before
      .map((entry, i) => {
        const after = snap.after[i]
        return `<tr><td>${i === snap.before.length - 1 ? t("合约", "Contract") : desk(i)}</td><td>${number(entry.btc / 1e8)}</td><td>${delta(after.btc - entry.btc, 1e8)}</td><td>${number(entry.usd / 1e6)}</td><td>${delta(after.usd - entry.usd, 1e6)}</td></tr>`
      })
      .join("")
    $("ledger").innerHTML = `<p>${t("批次哈希", "Batch hash")}　<code>${hash()}</code></p>
      <p>${t("交易哈希", "Transaction hash")}　<code>${r.hash}</code></p>
      <p>${r.reason || "BatchSettled"}　·　${number(r.gas)} gas　·　${untouched ? t("余额未变", "Balances unchanged") : t("余额已更新", "Balances updated")}</p>
      <div><table><thead><tr><th>${t("交易台", "Desk")}</th><th>${t("期初", "Before")} tBTC</th><th>Δ tBTC</th><th>${t("期初", "Before")} tUSDC</th><th>Δ tUSDC</th></tr></thead><tbody>${rows}</tbody></table></div>`
    updateRequest()
    inspect()
    controls()
  }
  function inspect() {
    const row = current().receipt.trace[focus]
    root.querySelectorAll("[data-step]").forEach((b, i) => b.setAttribute("aria-pressed", i === focus))
    const tag = (account) => desk(packet.owners.indexOf(account) - 2)
    const outcome =
      row &&
      (!row.ok
        ? t("授权不足", "Short allowance")
        : phase === 0
          ? t("已回滚", "Reverted")
          : t("已生效", "Settled"))
    $("detail").innerHTML = row
      ? `<span>${tag(row.from)} <i>→</i> ${tag(row.to)}</span> <b>${money(row)}</b><span>${outcome}</span>`
      : t("未发起任何转账", "No transfer attempted")
    diagram($("diagram"), packet, phase, focus, t)
  }
  function showShare() {
    $("share").hidden = !checked || !passed || checked.batchHash !== hash()
    if ($("share").hidden) return
    root.querySelectorAll("[data-pick]").forEach((b, i) => b.setAttribute("aria-pressed", i === selected))
    $("save").textContent = t("导出 " + desk(selected) + " 的凭证", "Save " + desk(selected) + "’s proof")
  }
  function controls() {
    showShare()
    for (const id of ["run", "verify", "download", "reset", "position"]) $(id).disabled = !!operation
    $("reset").hidden = packet === sample
    $("verify").setAttribute("aria-busy", operation === "verify")
    $("status").className = operation ? "working" : passed ? "passed" : ""
    $("status").textContent = status || t("本地 EVM · 测试资产", "Local EVM · Test assets")
    updateRequest()
  }
  async function perform(task) {
    if (operation) return
    operation = task
    passed = false
    checked = null
    selected = 0
    const progress = (stage, i) => {
      if (stage === "proof") status = t("处理限额证明 ", "Checking proofs ") + (i + 1) + " / 6"
      else if (stage === "vm") status = t("正在部署本地合约…", "Deploying local contracts…")
      else if (stage === "sign") status = t("正在签署分配方案…", "Signing allocations…")
      else if (stage.startsWith("short-"))
        status = t("正在执行授权不足的批次…", "Testing the short allowance…")
      else if (stage === "settle") status = t("正在补足授权并结算…", "Restoring allowance and settling…")
      else if (stage === "replay") status = t("正在测试重复提交…", "Resubmitting the batch…")
      else if (stage === "verified" && i === 5 && task === "verify")
        status = t("正在重建签名交易…", "Reconstructing transactions…")
      controls()
    }
    try {
      progress("vm")
      if (task === "run") {
        const next = await runExperiment(requested, progress)
        packet = next
        phase = 0
        focus = lastFault() - 1
        status = t(
          "三次提交已完成。独立复验后可导出单方凭证。",
          "All attempts completed. Re-execute to export one desk’s proof.",
        )
      } else {
        const reproduced = await audit(packet, progress)
        if (reproduced.batchHash !== hash()) throw Error("BATCH")
        status =
          t("复验通过 · ", "Verified · ") +
          packet.proofs.length +
          t(" 份证明 · ", " proofs · ") +
          packet.receipts.length +
          t(" 份回执", " receipts")
        checked = reproduced
        passed = true
      }
    } catch {
      status =
        task === "run"
          ? t("运行失败，仍显示上一批次。请重试。", "Run failed. Previous batch retained. Retry.")
          : t("复验失败，请检查回执和版本。", "Verification failed. Check receipt and version.")
    } finally {
      operation = null
      paint()
    }
  }
  mount()
  return () => {
    status = operation ? t("正在执行…", "Executing…") : passed ? t("复验通过", "Verified") : ""
    mount()
  }
}
