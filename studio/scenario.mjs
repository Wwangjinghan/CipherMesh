import { observe, simulate, assess } from "./planner.mjs"
const money = (n) => (n / 1e6).toLocaleString("en-US", { maximumFractionDigits: 6 })
const units = (n) => (n / 1e8).toLocaleString("en-US", { maximumFractionDigits: 8 })
const label = (i) => "ABCDEFGH"[i]
const $ = (id) => document.getElementById(id)
const display = (n) => Number(n.toPrecision(4)).toLocaleString("en-US", { maximumSignificantDigits: 4 })

export function scenario(rows, book, index, chosen) {
  const market = observe(rows, index)
  const initial = market.before.rows[index].quote
  const max = book[index].ceiling / 1e6
  const original = initial / 1e6
  const cap = Math.min(max, chosen ?? (original > max ? max : Math.max(1, Math.floor(original * 0.75))))
  return {
    market,
    candidates: simulate(market),
    index,
    cap,
    max,
    scale: Math.max(1, Math.min(max, Math.ceil(original * 1.1))),
  }
}

export function showScenario({ state: s, book, t, select, commit, started }) {
  const { market: m, index: i, candidates, max, scale } = s
  const before = m.before.rows[i]
  const box = $("scenarioPane")
  const initial = before.quote / 1e6
  box.innerHTML = `<div class="head">
   <div class="line"><h1>${t("风控推演", "Risk simulation")}</h1><span class="badge">${t("本地试算 · 不会签名", "Local simulation · No signatures")}</span></div>
   <div class="line"><button class="btn" data-go="view:0">${t("返回工作台", "Return to Studio")}</button><button class="btn" data-go="csv">${t("导入订单", "Import CSV")}</button></div>
  </div>
  <div class="grid labgrid">
   <section class="market">
    <div class="metrics" id="impact"></div>
    <div class="between curveTitle"><b>${label(i)} · ${t("成交额", "Notional")} <small>tUSDC</small></b><div class="legend"><span class="buy">${t("可行", "Eligible")}</span><span class="sell">${t("已排除", "Excluded")}</span></div></div>
    <div id="curve" tabindex="0" role="slider" aria-label="${t("逐一查看候选方案", "Inspect candidates")}" aria-valuemin="1" aria-valuemax="${candidates.length}"></div>
    <div class="curveFoot" id="pointText"></div>
   </section>
   <aside class="plan">
    <div class="between panelHead"><h2>${t("调低成交额上限", "Tighten a limit")}</h2>
     <select id="target" aria-label="${t("选择交易台", "Select desk")}">${m.before.rows.map((r, k) => `<option value="${k}" ${k === i ? "selected" : ""}>${t("交易台", "Desk")} ${label(k)} · ${r.side ? t("卖方", "Sell") : t("买方", "Buy")}</option>`).join("")}</select></div>
    <div class="planBody">
     <label for="ceiling">${t("模拟成交额上限", "Simulated limit")} · tUSDC</label>
     <div class="limitInput"><input id="ceiling" type="number" min="1" step="1" max="${max}" value="${s.cap}"><small>${t("仅本机可见", "Local only")}</small></div>
     <input id="moveCap" aria-label="${t("调整成交额上限", "Adjust limit")}" type="range" min="1" max="${scale}" value="${Math.min(scale, s.cap)}">
     <div class="capKeys">${[50, 75, 90, 100].map((v) => `<button data-pct="${v}" ${!initial || Math.ceil((initial * v) / 100) > max ? "disabled" : ""}>${v}%</button>`).join("")}</div>
     <p class="sub">${t("原成交额 ", "Base notional ")}${money(before.quote)} tUSDC<br>${t("原成交额上限 ", "Existing cap ")}${money(book[i].ceiling)} tUSDC</p>
     <div class="change" id="suggest" aria-live="polite"></div>
     <button id="accept" class="primary">${t("采纳方案并返回", "Apply to order book")}</button>
     <p class="sub">${started ? t("采纳后将替换当前批次，原有签名不会沿用。请先保存需要的凭证。", "Applying replaces the active batch and its signatures. Save any receipt first.") : t("采纳后仅更新本地订单草稿，各方仍需提供限额证明并签名。", "Only the local draft changes. Each desk must still prove and sign.")}</p>
    </div>
    <div class="rationale" id="reasons"></div>
   </aside>
   <article>
    <div class="between tablehead"><h2>${t("各方成交情况", "Allocation impact")}</h2><small>${t("比较原订单与建议方案", "Original vs. proposed")}</small></div>
    <div class="scroll" id="changes"></div>
   </article>
  </div>`
  let current,
    active = -1
  const target = $("target"),
    input = $("ceiling"),
    slider = $("moveCap"),
    curve = $("curve")
  target.onchange = () => select(Number(target.value))
  input.oninput = () => update(input.valueAsNumber)
  slider.oninput = () => {
    input.value = slider.value
    update(slider.valueAsNumber)
  }
  box.querySelectorAll("[data-pct]").forEach(
    (b) =>
      (b.onclick = () => {
        const ratio = +b.dataset.pct / 100
        const value = ratio === 1 ? Math.ceil(initial) : Math.max(1, Math.floor(initial * ratio))
        input.value = String(value)
        update(value)
      }),
  )
  $("accept").onclick = () => {
    if (current?.best && input.checkValidity()) commit(s.cap * 1e6)
  }
  function update(cap) {
    const valid = Number.isSafeInteger(cap) && cap > 0 && cap <= max
    if (valid) {
      s.cap = cap
      slider.value = String(Math.min(cap, scale))
    }
    input.setAttribute("aria-invalid", !valid)
    const caps = book.map((o, k) => (i === k ? (valid ? cap * 1e6 : 0) : o.ceiling))
    current = assess(candidates, caps)
    const { best, count, points } = current
    const to = best?.result
    const keep = to ? (100 * to.volume) / m.before.volume : 0
    const metrics = [
      [t("原成交量", "Initial volume"), units(m.before.volume), "tBTC"],
      [t("调整后成交量", "New volume"), to ? units(to.volume) : "—", "tBTC"],
      [t("成交量保留比例", "Retained"), to ? display(keep) + "%" : "—", ""],
      [t("可行方案", "Eligible"), count + " / " + points.length, ""],
    ]
    $("impact").innerHTML = metrics
      .map(([name, val, u]) => `<div><small>${name}</small><b>${val} <em>${u}</em></b></div>`)
      .join("")
    const reasons = !valid
      ? t("输入 1 到 " + max + " 的整数。", "Enter an integer between 1 and " + max + ".")
      : !m.before.volume
        ? t("最高买价低于最低卖价。请先调整限价。", "Prices do not cross. Review the limits.")
        : !best
          ? t(
              "没有方案能让本方成交且各方均不超限。请调整成交额上限或选择其他交易台。",
              "No candidate fills this desk within all caps. Try a different limit or desk.",
            )
          : best.qty === before.qty
            ? t("原委托量已符合限额要求。", "The original size meets this limit.")
            : t("将交易台 " + label(i) + " 的委托量调整为", "Resize " + label(i) + " to")
    $("suggest").innerHTML = `<span class="${best ? "" : "sell"}">${reasons}</span>${
      best
        ? `<b>${units(best.qty)} <small>tBTC</small></b>
    <div class="pair"><span>${t("本方成交额", "Desk notional")}</span><span>${money(best.quote)}</span></div>
    <div class="pair"><span>${t("剩余成交限额", "Headroom")}</span><span class="buy">${money(cap * 1e6 - best.quote)}</span></div>`
        : ""
    }`
    $("accept").disabled = !best || !valid || (best.qty === before.qty && cap === max)
    $("reasons").innerHTML =
      `<h3>${t("筛选依据", "Decision record")}</h3>` +
      [
        [
          t("市场分析", "Research"),
          t(
            "买单总量 " + units(m.bids) + " tBTC，卖单总量 " + units(m.asks) + " tBTC。",
            "Bids " + units(m.bids) + ", asks " + units(m.asks) + " tBTC.",
          ),
        ],
        [
          t("量化测算", "Quant"),
          t(
            "按原委托量的 1% 至 100% 逐一试算，以聪为单位向下取整并去重。",
            "Reprice sizes from 1% to 100%, rounding down to distinct satoshis.",
          ),
        ],
        [
          t("风险检查", "Risk"),
          t(
            "排除任一方超限或所选交易台未成交的方案。",
            "Exclude cap breaches and zero fills for the selected desk.",
          ),
        ],
        [
          t("方案选择", "Supervisor"),
          t(
            "优先选择总成交量最大的方案。若成交量相同，选择委托量改动最小的方案，交由人工确认。",
            "Maximize batch volume, then minimize the size change. Await human approval.",
          ),
        ],
      ]
        .map(([k, v]) => `<div><b>${k}</b><span>${v}</span></div>`)
        .join("")
    const fields = t(
      ["交易台", "原成交量 · tBTC", "新成交量 · tBTC", "新成交额 · tUSDC", "成交额变化"],
      ["Desk", "Initial · tBTC", "New · tBTC", "New · tUSDC", "∆ notional"],
    )
    $("changes").innerHTML =
      `<table><thead><tr>${fields.map((v) => `<th>${v}</th>`).join("")}</tr></thead><tbody>` +
      m.before.rows
        .map((r, k) => {
          const row = to?.rows[k]
          const delta = row ? row.quote - r.quote : 0
          return `<tr class="${i === k ? "selectedDesk" : ""}"><td class="${r.side ? "sell" : "buy"}">${label(k)} · ${r.side ? t("卖", "Sell") : t("买", "Buy")}</td>
        <td>${units(r.fill)}</td><td>${row ? units(row.fill) : "—"}</td><td>${row ? money(row.quote) : "—"}</td>
        <td>${row ? (delta > 0 ? "+" : "") + money(delta) : "—"}</td></tr>`
        })
        .join("") +
      "</tbody></table>"
    active = best ? points.indexOf(best) : points.length - 1
    draw()
  }
  function draw() {
    const w = curve.clientWidth,
      h = curve.clientHeight
    if (!w || !h) return
    const { points, best } = current
    const n = points.length,
      l = w < 480 ? 57 : 76,
      r = w - 14,
      top = 31,
      b = h - 32
    const step = (r - l) / n
    const maximum = Math.max(...points.map((p) => p.quote), 1)
    const ceiling = Math.min(s.cap * 1e6, maximum * 1.3)
    const peak = Math.max(maximum, ceiling) * 1.045
    const x = (k) => l + (k + 0.5) * step,
      y = (v) => b - ((b - top) * v) / peak
    const path = (d, color, more = "") => `<path d="${d}" fill="none" stroke="${color}" ${more}/>`
    const txt = (x, y, str, anchor = "start", c = "var(--sub)") =>
      `<text x="${x}" y="${y}" text-anchor="${anchor}" fill="${c}">${str}</text>`
    let g = ""
    for (let k = 0; k <= 4; k++) {
      const amount = (k * peak) / 4
      const val = amount / 1e6
      const compact =
        val > 999999 ? (val / 1e6).toFixed(2) + "m" : val > 999 ? (val / 1e3).toFixed(1) + "k" : display(val)
      g += path(`M${l} ${y(amount)} H${r}`, "var(--line)") + txt(l - 9, y(amount) + 4, compact, "end")
    }
    const ticks = new Set([
      0,
      Math.ceil(n * 0.25) - 1,
      Math.ceil(n * 0.5) - 1,
      Math.ceil(n * 0.75) - 1,
      n - 1,
    ])
    for (const k of ticks) {
      const pct = Math.round((points[k].qty * 100) / before.qty)
      g += txt(x(k), b + 22, pct + "%", k === 0 ? "start" : k === n - 1 ? "end" : "middle")
    }
    points.forEach((p, k) => {
      const color = p.ok ? "var(--buy)" : "var(--sell)"
      const width = Math.max(1, Math.min(step * 0.74, 33))
      g += `<rect x="${x(k) - width / 2}" y="${y(p.quote)}" width="${width}" height="${Math.max(1, b - y(p.quote))}" fill="${color}" opacity="${p.ok ? 0.4 : 0.24}"/>`
      g += path(`M${x(k) - width / 2} ${y(p.quote)}h${width}`, color, 'stroke-width="2.6"')
    })
    if (s.cap * 1e6 === ceiling && input.getAttribute("aria-invalid") === "false") {
      g += path(`M${l} ${y(ceiling)}H${r}`, "#ecddac", 'stroke-dasharray="4 4"')
      g += txt(l, y(ceiling) - 9, t("限额 ", "Limit ") + money(ceiling), "start", "#ecddac")
    }
    if (best) {
      const xx = x(points.indexOf(best)),
        yy = y(best.quote)
      g += path(`M${xx} ${top - 6}V${b}`, "#e3ebff", 'stroke-dasharray="2 3"')
      g += `<circle cx="${xx}" cy="${yy}" r="9" fill="#42bead" opacity=".25"/><circle cx="${xx}" cy="${yy}" r="4" fill="white"/>`
      g += txt(Math.min(r - 33, Math.max(l + 33, xx)), 13, t("建议委托", "Selected"), "middle", "white")
    }
    curve.innerHTML = `<svg aria-hidden="true" viewBox="0 0 ${w} ${h}">${g}<path id="cursorLine" stroke="white" opacity=".65"/></svg>`
    function inspect(k) {
      active = Math.max(0, Math.min(k, n - 1))
      const p = points[active]
      $("cursorLine").setAttribute("d", `M${x(active)} ${b} V${y(p.quote)}`)
      const note =
        p === best
          ? t("建议", "Selected")
          : p.ok
            ? t("可行", "Eligible")
            : p.blocked.length
              ? p.blocked.map(label).join(" / ") + t(" 超限", " over limit")
              : t("未成交", "No fill")
      const info =
        t("委托 ", "Size ") +
        units(p.qty) +
        " tBTC   ·   " +
        t("成交额 ", "Notional ") +
        money(p.quote) +
        " tUSDC"
      $("pointText").innerHTML = `<span>${info}</span><b class="${p.ok ? "buy" : "sell"}">${note}</b>`
      curve.setAttribute("aria-valuenow", active + 1)
      curve.setAttribute("aria-valuetext", info + " " + note)
    }
    inspect(active)
    curve.onpointermove = curve.onpointerdown = (e) =>
      inspect(Math.floor((e.clientX - curve.getBoundingClientRect().left - l) / step))
    curve.onpointerleave = () => inspect(best ? points.indexOf(best) : n - 1)
    curve.onkeydown = (e) => {
      if (["ArrowRight", "ArrowLeft"].includes(e.key)) {
        e.preventDefault()
        inspect(active + (e.key === "ArrowRight" ? 1 : -1))
      }
    }
  }
  update(s.cap)
  const resize = new ResizeObserver(draw)
  resize.observe(curve)
  return () => resize.disconnect()
}
