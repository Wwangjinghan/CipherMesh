import { experimentPanel } from "./experiment-ui.mjs"
import filmReceipt from "./showcase/CipherMesh-receipt.json"
import { prepare, audit, validate, preview } from "./round.mjs"
import { drawBook } from "./chart.mjs"
import { scenario, showScenario } from "./scenario.mjs"
import { approvePlan, template, parseOrders } from "./planner.mjs"
import { deskReader, downloadFile } from "./desk-ui.mjs"
import examples from "./build/samples.json"
const screens = ["studio", "verify", "scenarioPane", "proofPane", "experimentPane"]
const routes = ["studio", "verify", "lab", "deskProof", "experiment"]
const $ = (id) => document.getElementById(id)
const paths = {
  play: "M6 4 20 12 6 20Z",
  arrow: "M4 12H20 M13 5 20 12 13 19",
  reset: "M3 4V10H9 M3 10A9 9 0 1 1 5 18",
  edit: "M3 21 8 20 21 7 17 3 4 16Z M14 6 18 10",
  save: "M12 2V16 M6 10 12 16 18 10 M3 16V21H21V16",
  yes: "M4 12 10 18 20 6",
  up: "M5 19 19 5 M5 5H19V19",
  file: "M5 2H14L19 7V22H5Z M9 12H15M9 16H15",
}
function icon(name) {
  return (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="' +
    paths[name] +
    '"/></svg>'
  )
}
const presets = [
  [
    [0, 12, 672],
    [0, 10, 658],
    [0, 8, 650],
    [1, 9, 631],
    [1, 8, 636],
    [1, 7, 640],
  ],
  [
    [0, 6, 660],
    [0, 4, 650],
    [1, 8, 640],
  ],
  [
    [0, 17, 665],
    [0, 8, 660],
    [0, 11, 658],
    [0, 6.25, 650],
    [1, 9, 621],
    [1, 10, 629],
    [1, 7.5, 630],
    [1, 9, 640],
  ],
  [
    [0, 6, 660, 300000],
    [0, 4, 650],
    [1, 8, 640],
  ],
  [
    [0, 6, 660],
    [0, 4, 650],
    [1, 8, 670],
  ],
]
// Only prefill the unsigned scenario slider. No URL can trigger a signature or change the order book.
let initialLimit = Number(new URLSearchParams(location.search).get("limitPct"))
if (location.hash !== "#lab" || !Number.isInteger(initialLimit) || initialLimit < 10 || initialLimit > 100)
  initialLimit = null
let refreshExperiment
const inlineExperiment =
  location.hash === "#experiment" &&
  new URLSearchParams(location.search).get("embed") === "lab" &&
  parent !== window
let view = 0,
  en = new URLSearchParams(location.search).get("lang") === "en",
  screen = Math.max(0, routes.indexOf(location.hash.slice(1))),
  preset = 0,
  book,
  quote,
  round,
  tab = 0,
  busy = false,
  auto = false,
  checked = [],
  signed = [],
  pending = "",
  last = "",
  error = "",
  uploaded = null,
  auditText = "",
  auditOk = false,
  toastTimer
const t = (zh, eng) => (en ? eng : zh)
const pretty = (num, digits = 8) => num.toLocaleString("en-US", { maximumFractionDigits: digits })
const base = (x) => pretty(x / 1e8),
  usd = (x) => pretty(x / 1e6)
const short = (h) => h.slice(0, 8) + "…" + h.slice(-6)
const tag = (i) => "ABCDEFGH"[i]
const side = (o) => (o.side ? t("卖方", "Sell") : t("买方", "Buy"))
const badge = (o, i) => `<span class="pill ${o.side ? "sell" : "buy"}">${side(o)} · ${tag(i)}</span>`
const tick = (ms) => new Promise((r) => setTimeout(r, ms))
const set = (id, html) => ($(id).innerHTML = html)
const action = (key, text, cls = "btn", disabled = false) =>
  `<button data-go="${key}" class="${cls}" ${disabled ? "disabled" : ""}>${text}</button>`
const kv = (pairs) =>
  '<div class="kv">' + pairs.map(([a, b]) => `<div><span>${a}</span><b>${b}</b></div>`).join("") + "</div>"
const table = (columns, rows) =>
  `<table><thead><tr>${columns.map((c) => "<th>" + c + "</th>").join("")}</tr></thead><tbody>${rows.map((r) => "<tr>" + r.map((x) => "<td>" + x + "</td>").join("") + "</tr>").join("")}</tbody></table>`
const msg = (text, type = "") => `<div class="call ${type}" role="status">${text}</div>`
const presetNames = () =>
  en
    ? ["Six desks", "Three desks", "Eight desks", "Over budget", "No cross", "Custom"]
    : ["六个交易台", "三个交易台", "八个交易台", "成交额超限", "买卖价不匹配", "自定义订单"]
const steps = () =>
  en
    ? {
        alter: "Changed payment",
        short: "Short allowance",
        settle: "Settlement",
        replay: "Duplicate submission",
      }
    : { alter: "篡改扣款额", short: "末笔授权不足", settle: "原子结算", replay: "重复提交" }
// Keep the original event or revert name available in the receipt inspector.
const contractResult = (reason) => {
  if (!reason) return "已结算"
  if (reason === "InvalidAllocation") return "分配方案无效"
  if (reason === "ERC20InsufficientAllowance") return "转账授权额度不足"
  if (reason === "BatchReplay") return "拒绝重复提交"
  return reason
}
const getStep = (k) => round?.snapshots.find((s) => s.mode === k)
const signedAll = () => round && signed.length === book.length
const blocked = () => quote.rows.findIndex((r, i) => r.quote > book[i].ceiling)
let session
let labSession,
  plan,
  verifiedRound,
  deskState = {},
  releasePanel
const sleepAuto = async (ms) => {
  if (auto) await tick(ms)
}
function toast(text) {
  $("toast").textContent = text
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => ($("toast").textContent = ""), 3400)
}
function loadPreset(i) {
  preset = i
  book = presets[i].map(([side, q, limit, cap]) => ({
    side,
    qty: Math.round(q * 1e8),
    limit,
    ceiling: (cap || 2500000) * 1e6,
  }))
  reset()
}
function reset(next) {
  closeTrace()
  tab = 0
  round = null
  checked = []
  signed = []
  last = ""
  pending = ""
  auto = false
  error = ""
  labSession = plan = null
  deskState = {}
  verifiedRound = null
  auditOk = false
  uploaded = null
  auditText = ""
  session = next ?? preview(book)
  quote = session.result
  render()
}
function header() {
  document.documentElement.lang = en ? "en" : "zh-CN"
  document.title = t("清算工作台 · CipherMesh", "Clearing Studio — CipherMesh")
  $("lang").textContent = t("EN", "中文")
  $("lang").setAttribute("aria-label", t("切换到英文", "Switch to Chinese"))
  $("help").setAttribute("aria-label", t("工作台说明", "About"))
  $("envLabel").textContent = t("本地 EVM", "Local EVM")
  set(
    "nav",
    [
      [0, t("清算工作台", "Clearing Studio")],
      [2, t("风控推演", "Scenarios")],
      [4, t("结算实验", "Settlement lab")],
      [3, t("单方凭证", "Desk proof")],
      [1, t("整批复验", "Verify receipt")],
    ]
      .map(([i, s]) => action("view:" + i, s, screen === i ? "active" : "", busy))
      .join(""),
  )
  screens.forEach((name, i) => {
    $(name).hidden = screen !== i
  })
  if (location.protocol === "https:" || location.protocol === "http:") {
    const url = new URL(location.href)
    url.searchParams.set("lang", en ? "en" : "zh")
    url.hash = screen ? routes[screen] : ""
    if (url.href !== location.href) history.replaceState(null, "", url)
  }
  $("nav").querySelector(".active").setAttribute("aria-current", "page")
  set(
    "footer",
    `<span>${t("单机模拟多个交易台 · 使用测试资产和开发用证明参数 · 不涉及真实资金", "Test assets · One device simulates all desks · Development proof parameters · No real funds")}</span>${action("help", t("工作台说明", "About this sandbox"), "")}`,
  )
}
function render() {
  releasePanel?.()
  releasePanel = null
  header()
  if (screen === 4) {
    document.title = t("结算实验 · CipherMesh", "Settlement lab · CipherMesh")
    if (refreshExperiment) refreshExperiment()
    else refreshExperiment = experimentPanel($("experimentPane"), filmReceipt, t, !inlineExperiment)
    return
  }
  if (screen === 1) return renderAudit()
  if (screen === 2) return renderPlan()
  if (screen === 3) {
    const current = deskState.fromAudit ? verifiedRound : getStep("settle") ? round : null
    const samples = current ? current.result.rows.map((_, i) => current.disclose(i)) : examples.samples
    const source = current
      ? deskState.fromAudit
        ? t("已复验的批次", "Verified receipt")
        : t("当前批次", "Current batch")
      : examples.filmed
        ? t("回滚演示", "Rollback demo")
        : t("示例凭证", "Sample proof")
    releasePanel = deskReader({
      root: $("proofPane"),
      t,
      samples,
      source,
      prior: deskState,
      remember: (data) => (deskState = { ...data, fromAudit: deskState.fromAudit }),
    })
    return
  }
  set("title", "tBTC <span>/</span> tUSDC")
  set("demo", t("模拟结算", "Sandbox"))
  set(
    "tools",
    `<select id="scenario" aria-label="${t("订单场景", "Scenario")}" ${busy ? "disabled" : ""}>${presetNames()
      .map(
        (p, i) =>
          `<option value="${i}" ${i === preset ? "selected" : ""} ${i === 5 ? "disabled" : ""}>${p}</option>`,
      )
      .join("")}</select>` +
      action("reset", icon("reset") + t("重置", "Reset"), "btn", busy) +
      (auto
        ? action("stop", t("暂停演示", "Pause tour"), "btn dark")
        : action(
            "auto",
            icon("play") + t("演示全流程", "Run demo"),
            "btn dark",
            busy || blocked() >= 0 || !quote.volume,
          )),
  )
  $("scenario").onchange = (e) => loadPreset(Number(e.target.value))

  const demand = book.filter((o) => !o.side).reduce((s, o) => s + o.qty, 0)
  set(
    "metrics",
    [
      [t("统一成交价", "Clearing price"), quote.price ? pretty(quote.price * 100) : "—", "tUSDC"],
      [
        getStep("settle") ? t("已结算金额", "Settled notional") : t("撮合金额", "Matched notional"),
        usd(quote.price * quote.volume),
        "tUSDC",
      ],
      [t("成交量", "Volume"), base(quote.volume), "tBTC"],
      [t("买单成交比例", "Bid fill"), pretty((quote.volume * 100) / demand, 2) + "%", ""],
    ]
      .map(
        ([title, value, unit]) =>
          "<div><small>" + title + "</small><b>" + value + " <em>" + unit + "</em></b></div>",
      )
      .join(""),
  )
  set(
    "chartMenu",
    '<div class="chartTabs">' +
      [t("订单深度", "Order depth"), t("成交分配", "Allocations")]
        .map((label, i) => action("graph:" + i, label, view === i ? "chosen" : ""))
        .join("") +
      '</div><div class="legend"><span class="buy">' +
      t("买方", "Bids") +
      '</span><span class="sell">' +
      t("卖方", "Asks") +
      "</span> tBTC</div>",
  )
  rail()
  renderTable()
  drawBook(quote, view, en)
}

function rail() {
  const n = book.length,
    fault = blocked(),
    settled = getStep("settle"),
    ran = getStep("replay")
  const stage = !quote.volume ? 0 : !round ? 1 : !signedAll() ? 2 : !settled ? 3 : 4
  const labels = [
    [t("撮合", "Matching"), t(n + " 个交易台 · 按比例分配", n + " desks · Pro-rata fills")],
    [t("限额证明", "Limit proofs"), "" + checked.length + " / " + n + " · Groth16"],
    [t("逐方授权", "Authorizations"), "" + signed.length + " / " + n + " · EIP-712"],
    [
      t("原子结算", "Atomic settlement"),
      settled ? short(settled.receipt.hash) : t("等待各方签名", "All signatures required"),
    ],
  ]
  let desc = t(
    "各方先证明成交额未超限，再签名确认收付金额。",
    "Each desk proves its notional fits its private limit, then approves the exact transfer.",
  )
  let type = "",
    ctas = action("prove", t("生成并核验限额证明", "Prove & verify limits"), "primary", busy)
  if (!quote.volume || fault >= 0) {
    type = "bad"
    desc = !quote.volume
      ? t("最高买价低于最低卖价，无法成交。", "Bids are below asks. No match to settle.")
      : t(
          tag(fault) + " 的成交额超出上限。请调整委托量或成交额上限。",
          tag(fault) + " exceeds its private budget. Adjust size or budget.",
        )
    ctas =
      action("edit", t("调整订单", "Adjust orders"), "btn") +
      (fault >= 0 ? action("view:2", t("寻找可行方案", "Find feasible size"), "primary") : "")
  } else if (settled) {
    type = "success"
    desc = ran
      ? t(
          "重复提交已被拒绝。这批交易只结算了一次，合约未留存任何测试资产。",
          "Replay rejected. Settled once with zero tokens left in custody.",
        )
      : t(
          "各方余额已核对，合约未留存测试资产。可重复提交这批交易，检查是否会重复扣款。",
          "Balances reconcile. Resubmit the same batch to test double charging.",
        )
    ctas =
      action(
        ran ? "audit" : "replay",
        ran ? t("独立复验", "Verify independently") : t("测试重复提交", "Test replay"),
        "btn",
        busy,
      ) +
      action("export", icon("save") + t("导出完整回执", "Export batch"), "primary", busy) +
      action("view:3", t("查看单方凭证", "Share one desk only"), "btn singleLink", busy)
  } else if (signedAll()) {
    desc = t(
      "各方均已签名。可直接结算，也可先模拟最后一笔转账失败，验证整批转账是否会回滚。",
      "All signed. Try failing the final transfer before settlement.",
    )
    if (last === "short") {
      const count = getStep("short").receipt.innerTransfers
      desc = t(
        "最后一笔转账的授权额度差 1 聪。此前 " + count + " 笔转账已全部回滚，余额未变。现已补足授权额度。",
        "Short by one satoshi. All " + count + " prior transfers rolled back. Allowance restored.",
      )
      type = "bad"
    } else if (last === "alter") {
      desc = t(
        "尝试多扣 0.000001 tUSDC 后，合约拒绝了被篡改的分配方案。余额未变。",
        "Adding 0.000001 tUSDC triggered InvalidAllocation. Balances unchanged.",
      )
      type = "bad"
    }
    ctas =
      '<div class="mini">' +
      action("alter", t("篡改扣款额", "Alter debit"), "btn", busy || getStep("alter")) +
      action("short", t("末笔授权不足", "Fail final leg"), "btn", busy || getStep("short")) +
      "</div>" +
      action("settle", t("执行原子结算", "Settle atomically"), "primary", busy)
  } else if (round) {
    desc = t(
      "在订单表中选择交易台，核对收付金额并签名。各方均已签名后才能结算。",
      "Select a desk in the book to review its payment. Settlement needs every signature.",
    )
    ctas = action("all", t("模拟其余各方签名", "Sign remaining desks"), "primary", busy)
  }
  if (error) {
    desc = error()
    type = "bad"
    ctas = action("reset", t("重建批次", "Rebuild"), "primary", busy)
  }
  if (pending) {
    desc = pending
    type = ""
  }

  const currentLabel = error
    ? t("中断", "Stopped")
    : fault >= 0 || !quote.volume
      ? t("需调整", "Review")
      : settled
        ? t("已结算", "Settled")
        : busy
          ? t("执行中", "In progress")
          : t("待处理", "Pending")
  const orders = quote.rows
    .map(
      (r, i) =>
        '<button class="orderRow" data-go="desk:' +
        i +
        '" ' +
        (busy ? "disabled" : "") +
        '><span class="' +
        (r.side ? "sell" : "buy") +
        '">' +
        tag(i) +
        "　" +
        side(r) +
        "</span><b>" +
        base(r.fill) +
        "</b><span>" +
        (signed.includes(i)
          ? "✓"
          : r.quote > book[i].ceiling
            ? t("超额", "Over cap")
            : checked.includes(i)
              ? t("待签名", "Review")
              : t("核对", "Review")) +
        "</span></button>",
    )
    .join("")
  set(
    "rail",
    '<div class="between panelHead"><h2>' +
      t("结算指令", "Settlement ticket") +
      '</h2><span class="state">' +
      currentLabel +
      "</span></div>" +
      '<div class="rail">' +
      labels
        .map(
          ([a, b], i) =>
            '<div class="stage ' +
            (stage > i ? "done" : stage === i ? "current" : "future") +
            '"><span class="step">' +
            (stage > i ? "✓" : "") +
            "</span><div><b>" +
            a +
            "</b><p>" +
            b +
            "</p></div>" +
            (i === 0
              ? action("edit", t("编辑", "Edit"), "", busy)
              : i === 1 && round
                ? action("proofs", t("查看", "Inspect"), "", busy)
                : i === 3 && settled
                  ? action("tx:settle", t("回执", "Receipt"), "", busy)
                  : "") +
            "</div>",
        )
        .join("") +
      "</div>" +
      msg(desc, type) +
      '<div class="actions">' +
      ctas +
      "</div>" +
      '<div class="between reviewHead"><h3>' +
      t("逐方核对", "Desk review") +
      "</h3><small>" +
      t("成交量", "Allocation") +
      " · tBTC</small></div>" +
      orders +
      (getStep("short")
        ? action("trace:short", icon("play") + t("回放回滚过程", "Replay rollback"), "traceBtn", busy)
        : ""),
  )
}

function renderTable() {
  set(
    "tabs",
    [t("订单与分配", "Order book"), t("余额变化", "Balances"), t("交易回执", "Receipts")]
      .map((s, i) => action("tab:" + i, s, i === tab ? "active" : ""))
      .join(""),
  )
  set(
    "tabletools",
    tab === 0
      ? action("edit", icon("edit") + t("编辑订单", "Edit book"), "btn", busy)
      : getStep("settle")
        ? action("export", icon("save") + t("导出", "Export"), "btn", busy)
        : "",
  )
  if (tab === 0) {
    set(
      "table",
      table(
        en
          ? ["Desk", "Size · tBTC", "Limit", "Allocated · tBTC", "Fill rate", "Flow · tUSDC", "Status", ""]
          : ["交易台", "委托量 · tBTC", "限价", "成交量 · tBTC", "成交比例", "净收付 · tUSDC", "状态", ""],
        quote.rows.map((o, i) => {
          const pct = (o.fill / o.qty) * 100
          const txt =
            o.quote > book[i].ceiling
              ? t("超限", "Over limit")
              : getStep("settle")
                ? t("已结算", "Settled")
                : signed.includes(i)
                  ? t("已授权", "Signed")
                  : checked.includes(i)
                    ? t("已验证", "Proved")
                    : t("预览", "Preview")
          return [
            action("desk:" + i, badge(o, i), "participant", busy),
            base(o.qty),
            pretty(o.limit * 100),
            base(o.fill),
            `<span class="pct"><span style="width:${pct}%"></span></span><span class="ticker">${pretty(pct, 1)}%</span>`,
            (o.fill ? (o.side ? "+" : "−") : "") + usd(o.quote),
            '<span class="pill ' +
              (o.quote > book[i].ceiling ? "bad" : checked.includes(i) ? "good" : "") +
              '">' +
              txt +
              "</span>",
            action("desk:" + i, t("详情", "Details"), "", busy),
          ]
        }),
      ),
    )
  } else if (round?.snapshots.length) {
    if (tab === 1) {
      const snap = getStep("settle") || round.snapshots.at(-1)
      set(
        "table",
        table(
          en
            ? ["Desk", "tBTC before", "tBTC after", "tUSDC before", "tUSDC after", "Δ tUSDC"]
            : ["交易台", "结算前 tBTC", "结算后 tBTC", "结算前 tUSDC", "结算后 tUSDC", "tUSDC 净变化"],
          snap.before.map((a, i) => {
            const b = snap.after[i]
            return [
              book[i] ? badge(book[i], i) : t("结算合约", "Contract"),
              base(a.btc),
              base(b.btc),
              usd(a.usd),
              usd(b.usd),
              usd(b.usd - a.usd),
            ]
          }),
        ),
      )
    } else {
      set(
        "table",
        table(
          en
            ? ["Action", "Transaction", "EVM result", "Gas", "Transfers kept", ""]
            : ["动作", "交易哈希", "合约结果", "Gas", "生效转账数", ""],
          round.snapshots.map(({ mode, receipt: r }) => [
            steps()[mode],
            short(r.hash),
            '<span class="pill ' +
              (r.status ? "good" : "bad") +
              '">' +
              (en ? r.reason || "BatchSettled" : contractResult(r.reason)) +
              "</span>",
            pretty(r.gas),
            r.status ? r.innerTransfers : 0,
            (r.trace.length ? action("trace:" + mode, t("回放　", "Replay　"), "", busy) : "") +
              action("tx:" + mode, t("查看", "Inspect"), ""),
          ]),
        ),
      )
    }
  } else
    set(
      "table",
      '<div class="empty">' +
        t("提交合约交易后，数据会出现在这里。", "Submit a contract transaction to inspect its results.") +
        "</div>",
    )
}
function modal(title, body) {
  set(
    "dialog",
    '<div class="between"><h2>' + title + "</h2>" + action("close", "×", "icon") + "</div>" + body,
  )
  if (!$("dialog").open) $("dialog").showModal()
}
function renderPlan() {
  // A signed batch is immutable. Fork the book into fresh identities before
  // previewing a replacement. Unsigned drafts can reuse their tie-break IDs.
  if (!labSession) labSession = round || error ? preview(book) : session
  const rows = labSession.result.rows
  const choose = (index) => {
    plan = scenario(rows, book, index)
    render()
  }
  if (!plan) {
    let index = rows.findIndex((r, i) => r.quote > book[i].ceiling)
    if (index < 0)
      index = Math.max(
        0,
        rows.findIndex((r) => r.fill > 0),
      )
    plan = scenario(rows, book, index)
    if (initialLimit && preset === 0 && !round && index === 0) {
      plan.cap = Math.floor((rows[0].quote * initialLimit) / 100e6)
    }
    initialLimit = null
  }
  releasePanel = showScenario({
    state: plan,
    book,
    t,
    select: choose,
    started: !!round,
    commit: (cap) => {
      try {
        const approved = approvePlan(book, rows, plan.index, cap)
        const next = preview(approved.book, labSession.wallets)
        const expected = approved.result
        if (
          next.result.price !== expected.price ||
          next.result.volume !== expected.volume ||
          next.result.rows.some(
            (r, i) => r.fill !== expected.rows[i].fill || r.quote > approved.book[i].ceiling,
          ) ||
          JSON.stringify(next.result.legs) !== JSON.stringify(expected.legs)
        )
          throw Error("STALE")
        book = approved.book
        preset = 5
        screen = 0
        reset(next)
        window.scrollTo(0, 0)
        toast(t("已采纳试算方案。请重新核对并签名。", "Plan applied. Review and authorize the new draft."))
      } catch {
        toast(t("方案复算不一致，未更改订单。请重新试算。", "Recheck failed. The book is unchanged."))
      }
    },
  })
}
function importOrders() {
  modal(
    t("导入脱敏订单", "Import a redacted book"),
    '<p class="intro">' +
      t(
        "只接受本地测试数据。请勿包含姓名、账户或真实交易记录。导入后先预览，确认重新撮合才会替换当前批次。",
        "Use synthetic test data only. Omit names and accounts. Review the import before replacing this batch.",
      ) +
      "</p><pre>" +
      template +
      '</pre><p class="note">' +
      t(
        "请保留 CSV 表头。需有 2–4 个买方、1–4 个卖方。委托量最多保留 8 位小数，限价须为 100 的整数倍，成交额上限须为正整数。",
        "Keep the header. Use 2–4 buyers and 1–4 sellers, 8 decimals at most, 100-unit price ticks and whole-number caps.",
      ) +
      '</p><input id="csvInput" type="file" hidden accept=".csv,text/csv"><div class="error" id="csvProblem" role="status"></div><div class="actions">' +
      action("template", t("下载示例", "Sample CSV")) +
      '<button class="primary" id="csvPick">' +
      t("选择 CSV", "Choose CSV") +
      "</button></div>",
  )
  const input = $("csvInput")
  $("csvPick").onclick = () => input.click()
  input.onchange = async () => {
    const file = input.files[0]
    if (!file) return
    try {
      if (file.size > 4096) throw Error("FILE")
      const orders = parseOrders(await file.text())
      if (!$("dialog").open || !input.isConnected) return
      draft = orders.map((o) => [o.side, o.qty / 1e8, o.limit * 100, o.ceiling / 1e6])
      edit(false)
    } catch (e) {
      if (!$("dialog").open || !input.isConnected) return
      const row = e.message.match(/^ROW (\d+)$/)
      $("csvProblem").textContent = row
        ? t("第 " + row[1] + " 行格式或数值有误。", "Invalid row " + row[1] + ".")
        : t(
            "请检查表头、订单数量及买卖方向。文件应在 4 KiB 以内。",
            "Check the header, row count and sides. File limit 4 KiB.",
          )
      input.value = ""
    }
  }
}
function inspect(o) {
  $("raw").textContent = JSON.stringify(o, null, 2)
}
function desk(i) {
  const o = quote.rows[i]
  const pay = o.side ? base(o.fill) + " tBTC" : usd(o.quote) + " tUSDC"
  const receive = o.side ? usd(o.quote) + " tUSDC" : base(o.fill) + " tBTC"
  const canVote = round && !signed.includes(i) && !busy
  modal(
    side(o) + " " + tag(i) + " · " + t("分配确认", "Review allocation"),
    '<p class="intro">' +
      t(
        "请核对本方订单和收付金额。签名将绑定当前批次、成交金额和转账明细。",
        "Review the exact settlement. The signature binds the batch, transfer amounts and fill details.",
      ) +
      "</p>" +
      kv([
        [t("委托", "Order"), base(o.qty) + " tBTC @ " + pretty(o.limit * 100)],
        [t("支付", "Pay"), pay],
        [t("收取", "Receive"), receive],
        [t("成交额上限 · 本机可见", "Local limit"), usd(book[i].ceiling) + " tUSDC"],
        ...(round
          ? [
              [t("临时地址", "Local key"), o.owner],
              [t("批次", "Batch"), round.batchHash],
            ]
          : []),
      ]) +
      msg(
        signed.includes(i)
          ? t("已签名 · EIP-712", "Signed · EIP-712")
          : round
            ? t("限额证明已通过验证。", "Budget proof verified.")
            : t("当前是订单预览。", "This is an order preview."),
      ) +
      '<div class="actions">' +
      (canVote
        ? action("reject", t("拒绝本批次", "Decline batch")) +
          action("vote:" + i, t("批准并签名", "Approve & sign"), "primary")
        : action("close", t("返回", "Back"), "primary")) +
      "</div>",
  )
}
let draft = []
function edit(init = true) {
  if (init) draft = book.map((o) => [o.side, o.qty / 1e8, o.limit * 100, o.ceiling / 1e6])
  const buys = draft.filter((x) => !x[0]).length,
    sells = draft.length - buys
  modal(
    t("编辑订单", "Edit orders"),
    '<p class="intro">' +
      t(
        "分别设置各交易台的委托量（tBTC）、限价和成交额上限（tUSDC）。上限不会写入凭证。修改后须重新签名。",
        "Limits use 100 tUSDC ticks. Private caps stay out of receipts. Changes start a fresh session.",
      ) +
      "</p>" +
      '<div class="field">' +
      (en ? ["Desk", "tBTC", "Limit", "Private cap", ""] : ["交易台", "委托量", "限价", "成交额上限", ""])
        .map((x) => "<small>" + x + "</small>")
        .join("") +
      "</div>" +
      draft
        .map(
          (row, i) =>
            '<div class="field">' +
            badge({ side: row[0] }, i) +
            row
              .slice(1)
              .map(
                (x, j) =>
                  `<input id="f${i}_${j}" aria-label="${tag(i)} ${(en ? ["Quantity", "Price", "Cap"] : ["委托量", "限价", "成交额上限"])[j]}" type="number" min="${[0.00000001, 100, 1][j]}" step="${[0.00000001, 100, 1][j]}" max="${[100, 500000, 1e8][j]}" value="${x}">`,
              )
              .join("") +
            action("remove:" + i, "×", "", row[0] ? sells <= 1 : buys <= 2) +
            "</div>",
        )
        .join("") +
      '<div class="line">' +
      action("add:0", t("＋ 买方", "＋ Buyer"), "btn", buys === 4) +
      action("add:1", t("＋ 卖方", "＋ Seller"), "btn", sells === 4) +
      action("csv", t("导入 CSV", "Import CSV"), "btn") +
      "</div>" +
      '<div class="error" id="validation"></div><div class="note">' +
      t(
        "委托量须大于 0 且不超过 100，最多保留 8 位小数。限价须为 100 的整数倍，最高 500,000。成交额上限须为正整数，最高 1 亿。",
        "Size > 0 up to 100 with 8 decimals. Price ≤ 500,000. Integer cap ≤ 100 million.",
      ) +
      "</div>" +
      '<div class="actions">' +
      action("close", t("取消", "Cancel")) +
      action("apply", t("重新撮合", "Recalculate"), "primary") +
      "</div>",
  )
}
function collect() {
  for (const [i, row] of draft.entries())
    for (let j = 0; j < 3; j++) {
      const input = $("f" + i + "_" + j)
      if (
        !input.value ||
        !input.checkValidity() ||
        !Number.isFinite(input.valueAsNumber) ||
        (j === 0 && Math.abs(input.valueAsNumber * 1e8 - Math.round(input.valueAsNumber * 1e8)) > 0.00001)
      ) {
        $("validation").textContent = t(
          "请检查 " + tag(i) + " 的输入。",
          "Check the values for " + tag(i) + ".",
        )
        input.focus()
        return false
      }
      row[j + 1] = input.valueAsNumber
    }
  return true
}
function proofModal() {
  modal(
    t("成交限额证明", "Private budget proofs"),
    '<p class="intro">' +
      t(
        "各交易台分别证明成交额未超过事先承诺的上限。Solidity 验证器的公开输入包括成交额、临时地址和承诺值。下方列出各份证明的坐标。",
        "The Solidity verifier checks notional ≤ committed budget. The public inputs are the amount, address and commitment. Proof coordinates follow.",
      ) +
      '</p><pre id="raw"></pre>',
  )
  inspect(
    round.ordered.map((o, i) => ({
      desk: tag(o.index),
      owner: o.owner,
      quoteAtoms: o.quote,
      commitment: round.proofs[i][0],
      groth16: round.proofs[i].slice(1),
    })),
  )
}
function receipt(mode) {
  const snap = getStep(mode),
    r = snap.receipt
  modal(
    steps()[mode],
    kv([
      [t("交易哈希", "TX"), r.hash],
      [t("合约返回值", "EVM"), r.reason || "BatchSettled"],
      ["Gas", pretty(r.gas)],
      [t("已执行的内部转账", "Inner transfers"), r.innerTransfers],
      [t("最终生效的转账", "Committed transfers"), r.status ? r.innerTransfers : 0],
    ]) +
      msg(
        r.status
          ? t(
              "已逐一核对各方收付金额和剩余转账授权额度，合约余额为零。",
              "Per-desk changes reconciled. No tokens remain in the contract.",
            )
          : t(
              "交易已回滚。代币余额和转账授权额度均未改变，未留下转账事件。",
              "Reverted. Token balances and allowances are unchanged. No transfer logs survived.",
            ),
        r.status ? "success" : "bad",
      ) +
      '<pre id="raw"></pre>',
  )
  inspect(snap)
}
function about() {
  modal(
    t("模拟环境说明", "Reading the demo"),
    (en
      ? [
          [
            "What is real?",
            "Fresh keys sign the exact V2 intent and allocation. EthereumJS executes signed transactions against the compiled Solidity contracts, including two test tokens. No public network is used.",
          ],
          [
            "What stays private?",
            "A Groth16 circuit checks that the quote notional fits a salted, self-declared ceiling. The session operator sees the ceilings. They and the salts are excluded from exports. Orders, counterparties and amounts remain visible.",
          ],
          [
            "Who verifies?",
            "A separate Solidity verifier runs locally before a test signer issues the permit. V2 trusts that signer. This is a new budget circuit with local development parameters, not the repository’s EZKL model.",
          ],
          [
            "Limits",
            "This is a single-device simulation with independent temporary keys, one local clock and a fresh VM per batch. A file demonstrates consistency, not an external identity, credit, funds, or public finality. Use the same HTML build to verify it.",
          ],
        ]
      : [
          [
            "演示实际执行了哪些操作？",
            "系统为每个交易台单独生成临时密钥，用来签署 V2 交易意向和分配方案。EthereumJS 在本地执行已签名的交易，调用项目中的 Solidity 结算合约和两份测试代币合约。",
          ],
          [
            "哪些信息不会写入凭证？",
            "Groth16 证明用于核验成交额是否在承诺的限额内。成交额上限由各交易台自行设定，本机操作人员可以查看。凭证包含订单、地址和成交额，不包含成交额上限和随机盐值。",
          ],
          [
            "谁负责核验限额证明？",
            "独立的 Solidity 验证器逐一核验限额证明。核验通过后，由 V2 合约信任的测试签名方签发结算许可。此处使用新的限额证明电路和本地开发参数，未调用原有的 EZKL 模型。",
          ],
          [
            "边界",
            "各交易台均在同一设备上模拟。每批交易使用独立的虚拟机和固定的本地时间戳。同版本工作台可复验完整回执，但无法核实各方身份、资信或真实余额，也无法证明交易已在公链上最终确认。",
          ],
        ]
    )
      .map(([a, b]) => '<h3 style="margin-top:16px">' + a + '</h3><p class="intro">' + b + "</p>")
      .join("") + action("close", t("知道了", "Close"), "btn dark"),
  )
}

function progress(type, count, index) {
  if (type === "verified") checked.push(index)
  pending =
    type === "vm"
      ? t(
          "正在本地部署测试代币、验证器和结算合约…",
          "Deploying the tokens, verifier and settlement contract…",
        )
      : t(
          "正在验证 " + tag(index) + " 的限额证明 · " + (count + 1) + " / " + book.length,
          "Checking desk " + tag(index) + " · " + (count + 1) + " / " + book.length,
        )
  rail()
  renderTable()
}
async function prove() {
  round = await prepare(book, progress, null, session)
  quote = round.result
  pending = ""
  render()
}
async function vote(i) {
  pending = t(
    "正在为交易台 " + tag(i) + " 签署分配方案并授权转账…",
    "Signing and approving desk " + tag(i) + "…",
  )
  rail()
  await tick(20)
  await round.vote(i)
  signed.push(i)
  pending = ""
  render()
}
async function run(mode) {
  pending = t("正在执行合约 · ", "Running the contract · ") + steps()[mode]
  rail()
  await tick(40)
  await round.execute(mode)
  pending = ""
  last = mode
  tab = mode === "settle" ? 1 : 2
  render()
}
async function tour() {
  if (!round) await prove()
  await sleepAuto(600)
  for (let i = 0; i < book.length && auto; i++)
    if (!signed.includes(i)) {
      await vote(i)
      await sleepAuto(230)
    }
  if (!getStep("settle"))
    for (const m of ["alter", "short", "settle"]) {
      if (!auto) return
      if (!getStep(m)) {
        await run(m)
        if (m === "short" && auto) await showTrace(m, true)
        else await sleepAuto(2100)
      }
    }
  if (auto && !getStep("replay")) await run("replay")
}
function save() {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(round.report(), null, 2)], { type: "application/json" }),
  )
  const a = document.createElement("a")
  a.href = url
  a.download = "CipherMesh-" + round.batchHash.slice(2, 10) + ".json"
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 3000)
}
function renderAudit() {
  const finished = getStep("settle")
  set(
    "verify",
    '<div class="auditbox"><h1>' +
      t("在新建的虚拟机中复验", "Verify in a fresh VM") +
      '</h1><p class="intro">' +
      t(
        "拖入本版本导出的完整回执（JSON）。浏览器会重新部署合约、核验证明、重建已签名的交易并逐一核对回执。文件只在本机处理。",
        "Drop a receipt exported by this build. The browser redeploys contracts, verifies proofs, reconstructs signed transactions and compares receipts locally.",
      ) +
      '</p><div class="drop" id="drop"><input id="file" hidden type="file" accept=".json">' +
      action("open", icon("file") + t("选择完整回执", "Open receipt"), "primary", busy) +
      (finished ? action("verify", t("复验当前批次", "Use current batch"), "btn", busy) : "") +
      (examples.filmed ? action("sample", t("载入演示回执", "Use filmed receipt"), "btn", busy) : "") +
      "</div>" +
      (auditText ? msg(auditText(), busy ? "" : auditOk ? "success" : "bad") : "") +
      (auditOk && !busy
        ? kv([
            [t("批次哈希", "Batch"), uploaded.batchHash],
            [t("Groth16 证明数", "Groth16"), uploaded.proofs.length],
            [t("签名总数", "Signatures"), uploaded.signatures.length],
            [t("重算交易", "Transactions"), uploaded.receipts.length],
            [
              t("合约调用", "Batch calls"),
              uploaded.steps
                .map((k) =>
                  k.startsWith("short-")
                    ? t("授权不足 · 第 " + k.slice(6) + " 笔", "Short allowance at " + k.slice(6))
                    : steps()[k],
                )
                .join(" · "),
            ],
          ]) +
          '<div class="line auditControls">' +
          action("extract", t("提取单方凭证", "Extract desk proof"), "primary") +
          action("tamper", t("改动回执中的金额后复验", "Change one receipt unit and recheck"), "btn") +
          "</div>"
        : "") +
      '<p class="intro">' +
      t(
        "复验需使用相同的验证参数，只能确认本地执行结果是否一致，无法核实参与方的真实身份或公链上的交易。",
        "Verification checks consistency in this local environment. It cannot authenticate real counterparties or attest to public-chain execution.",
      ) +
      "</p></div>",
  )
  $("file").onchange = () => readFile($("file").files[0])
  $("drop").ondragover = (e) => e.preventDefault()
  $("drop").ondrop = (e) => {
    e.preventDefault()
    readFile(e.dataTransfer.files[0])
  }
}
async function readFile(file) {
  if (!file || busy) return
  try {
    if (file.size > 1e6) throw Error("size")
    const packet = JSON.parse(await file.text())
    if (screen === 1 && !busy) await verify(packet)
  } catch {
    auditOk = false
    auditText = () => t("无法读取，请选择小于 1 MB 的 JSON。", "Choose a JSON receipt under 1 MB.")
    renderAudit()
  }
}
async function verify(packet) {
  busy = true
  uploaded = null
  verifiedRound = null
  deskState = {}
  auditOk = false
  auditText = () => t("正在重建虚拟机…", "Rebuilding the VM…")
  render()
  try {
    verifiedRound = await audit(packet, (s, i) => {
      if (s === "verified") {
        auditText = () => t("已核验证明 ", "Verified proofs ") + (i + 1) + " / " + packet.book.length
        renderAudit()
      }
    })
    uploaded = packet
    auditOk = true
    auditText = () =>
      t(
        "复验通过。所有证明、签名、交易回执和余额均与重新执行的结果一致。",
        "Verified. Proofs, signatures, receipts and token balances match the reconstructed run.",
      )
  } catch (e) {
    auditText = () =>
      t(
        "复验未通过。请检查文件是否被更改，或使用生成时的同一版页面。",
        "Verification failed. Check the file and make sure you are using the same build.",
      ) +
      (["REPORT", "GROTH16", "SIGNATURE", "VERSION", "HISTORY"].includes(e.message) ? " · " + e.message : "")
  } finally {
    busy = false
    render()
  }
}
async function handle(key) {
  const [k, v] = key.split(":"),
    i = Number(v)
  if (k === "sample" && !busy) return verify(filmReceipt)
  if (k === "close") return $("dialog").close()
  if (k === "help") return about()
  if (k === "stop") {
    auto = false
    closeTrace()
    render()
    return
  }
  if (k === "exitTrace") return closeTrace()
  if (k === "pauseTrace") return traceState.toggle()
  if (k === "frame") return traceState.seek(i)
  if (k === "graph") {
    if (!traceState) {
      view = i
      render()
    }
    return
  }
  if (k === "tab") {
    tab = i
    renderTable()
    return
  }
  if (k === "tx") return receipt(v)
  if (busy) return
  if (k === "trace") {
    $("hero").scrollIntoView({ block: "nearest" })
    return showTrace(v)
  }
  closeTrace()
  if (k === "lang") {
    $("toast").textContent = ""
    en = !en
    render()
    return
  }
  if (k === "view") {
    $("toast").textContent = ""
    if (i === 3 && screen !== 3) deskState = {}
    if (i === 2 && screen !== 2) labSession = plan = null
    screen = i
    render()
    window.scrollTo(0, 0)
    return
  }
  if (k === "extract" && verifiedRound && auditOk) {
    deskState = { fromAudit: true }
    screen = 3
    render()
    window.scrollTo(0, 0)
    return
  }
  if (k === "csv") return importOrders()
  if (k === "template") return downloadFile("CipherMesh-Orders.csv", template, "text/csv")
  if (k === "reset") {
    reset()
    return
  }
  if (k === "desk") return desk(i)
  if (k === "proofs") return proofModal()
  if (k === "edit") return edit()
  if (k === "add" || k === "remove" || k === "apply") {
    if (!collect()) return
    if (k === "add") {
      draft.push([i, 2, i ? 64000 : 65000, 2500000])
      return edit(false)
    }
    if (k === "remove") {
      draft.splice(i, 1)
      return edit(false)
    }
    const updated = draft.map(([side, q, price, cap]) => ({
      side,
      qty: Math.round(q * 1e8),
      limit: price / 100,
      ceiling: cap * 1e6,
    }))
    validate(updated)
    book = updated
    preset = 5
    screen = 0
    $("dialog").close()
    reset()
    return
  }
  if (k === "reject") {
    $("dialog").close()
    reset()
    toast(
      t(
        "已拒绝。当前批次与所有临时授权已丢弃。",
        "Declined. The batch and local authorizations were discarded.",
      ),
    )
    return
  }
  if (k === "export") return save()
  if (k === "open") return $("file").click()
  if (k === "verify" || k === "audit") {
    screen = 1
    return verify(structuredClone(round.report()))
  }
  if (k === "tamper") {
    const copy = structuredClone(uploaded)
    copy.snapshots[0].after[0].usd++
    return verify(copy)
  }
  $("dialog").close()
  if (k === "auto" && getStep("replay")) reset()
  busy = true
  auto = k === "auto"
  render()
  try {
    if (k === "auto") await tour()
    else if (k === "prove") await prove()
    else if (k === "vote") await vote(i)
    else if (k === "all") {
      for (let j = 0; j < book.length; j++) if (!signed.includes(j)) await vote(j)
    } else if (steps()[k]) await run(k)
  } catch (e) {
    console.error(e)
    error = () =>
      t("执行未完成，未生成有效结算凭证。请重建批次。", "Execution interrupted. Rebuild this batch.")
  } finally {
    busy = false
    auto = false
    pending = ""
    render()
  }
}
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-go]")
  if (btn && !btn.disabled) handle(btn.dataset.go)
})
$("lang").onclick = () => handle("lang")
$("help").onclick = about

// Render observed nested ERC-20 calls, including calls lost to a parent revert.
let traceState
function closeTrace() {
  if (!traceState) return
  clearInterval(traceState.timer)
  $("trace")?.remove()
  traceState.resolve()
  traceState = null
}
function showTrace(mode, guided = false) {
  closeTrace()
  const receipt = getStep(mode).receipt
  const list = receipt.trace,
    n = list.length
  const deskName = (address) => tag(quote.rows.findIndex((o) => o.owner === address))
  $("hero").insertAdjacentHTML("beforeend", '<div id="trace" class="trace"></div>')
  return new Promise((resolve) => {
    const state = (traceState = { resolve, frame: 0, timer: null })
    function paint() {
      const f = state.frame,
        end = f === n + 1,
        fail = !receipt.status && f >= n
      const item = list[Math.min(n, f) - 1]
      const heading = end
        ? fail
          ? t("整批回滚，净转账为零", "Rolled back. Zero transfers kept.")
          : t("整批结算成功", "Batch committed")
        : fail
          ? t("最后一笔转账的授权额度差 1 聪", "One satoshi short")
          : item
            ? deskName(item.from) +
              " → " +
              deskName(item.to) +
              "　" +
              (item.asset === "tBTC" ? base(item.amount) : usd(item.amount)) +
              " " +
              item.asset
            : t("结算开始", "Settlement begins")
      const detail = end
        ? fail
          ? t(
              "两种代币的余额、转账授权额度和防重放标记均已恢复。补足授权后可重新提交。",
              "Balances, allowances and replay flags restored. Retry after approval.",
            )
          : t(
              "结算后已核对各方余额，结算合约没有留存代币。",
              "All balance changes reconciled. Zero custody residue.",
            )
        : fail
          ? t(
              "合约返回 ERC20InsufficientAllowance，外层调用将撤销之前的转账。",
              "ERC20InsufficientAllowance. The outer call will reverse earlier transfers.",
            )
          : t(
              "回放内部调用。只有整个交易成功，这些转账才会生效。",
              "Internal call replay. Transfers only stand if the entire transaction succeeds.",
            )
      const executed = list.slice(0, f).filter((e) => e.ok).length
      const metrics = [
        [t("内部调用成功", "Calls passed"), executed],
        [t("已回滚", "Rolled back"), end && fail ? executed : 0],
        [t("最终生效", "Committed"), end ? (fail ? 0 : n) : "—"],
      ]
      $("trace").classList.toggle("fail", fail)
      set(
        "trace",
        '<div class="between"><span class="eyebrow">' +
          t("EVM 调用记录", "EVM TRACE") +
          "　/　" +
          short(receipt.hash) +
          "</span>" +
          action("exitTrace", guided ? t("跳过回放", "Skip") : t("关闭回放", "Close"), "") +
          "</div>" +
          "<h2>" +
          heading +
          "</h2><p>" +
          detail +
          '</p><div class="track">' +
          list
            .map((e, i) => {
              const past = i < f
              return action(
                "frame:" + (i + 1),
                String(i + 1).padStart(2, "0") +
                  "<span>" +
                  (past ? (e.ok ? (end && fail ? "↶" : "✓") : "×") : "·") +
                  "</span>" +
                  deskName(e.from) +
                  "→" +
                  deskName(e.to),
                (past ? (!e.ok ? "fail" : end && fail ? "undo" : "pass") : "") + (i === f - 1 ? " on" : ""),
              )
            })
            .join("") +
          '</div><div class="summary">' +
          metrics
            .map(([k, v]) => '<div><span class="eyebrow">' + k + "</span><b>" + v + "</b></div>")
            .join("") +
          '</div><div class="controls">' +
          action("pauseTrace", state.timer ? "Ⅱ" : icon("play"), "") +
          '<input aria-label="' +
          t("回放进度", "Trace") +
          '" id="seek" type="range" min="0" max="' +
          (n + 1) +
          '" value="' +
          f +
          '"><span>' +
          Math.min(f, n) +
          " / " +
          n +
          "</span></div>",
      )
      $("seek").onchange = (e) => state.seek(Number(e.target.value))
    }
    state.seek = (f) => {
      clearInterval(state.timer)
      state.timer = null
      state.frame = f
      paint()
    }
    state.toggle = () => {
      if (state.timer) return state.seek(state.frame)
      if (state.frame >= n + 1) state.frame = 0
      state.timer = setInterval(
        () => {
          state.frame++
          if (state.frame === n + 1) {
            state.seek(n + 1)
            if (guided)
              setTimeout(() => {
                if (traceState === state && !state.timer && state.frame === n + 1) closeTrace()
              }, 2300)
          } else paint()
        },
        Math.max(325, Math.min(700, 4200 / n)),
      )
      paint()
    }
    state.toggle()
  })
}
if (inlineExperiment) {
  document.documentElement.classList.add("embed-experiment")
  const same = location.protocol === "file:" ? "*" : location.origin
  // The only inbound instruction is display language. No data, scripts, or transaction requests.
  window.addEventListener("message", (event) => {
    if (event.source !== parent || event.origin !== location.origin) return
    const locale = event.data?.ciphermeshLocale
    if (!["zh", "en"].includes(locale) || en === (locale === "en")) return
    en = locale === "en"
    render()
  })
  new ResizeObserver(() => {
    parent.postMessage(
      { ciphermeshHeight: Math.ceil($("experimentPane").getBoundingClientRect().height) },
      same,
    )
  }).observe($("experimentPane"))
}
loadPreset(0)
if (screen)
  window.addEventListener("load", () => requestAnimationFrame(() => window.scrollTo(0, 0)), { once: true })
