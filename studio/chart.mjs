// The only inputs to this chart are the active order book and its integer match.
let data
const plot = document.getElementById("plot")
const svg = (w, h, body) => `<svg class="chart" viewBox="0 0 ${w} ${h}" aria-hidden="true">${body}</svg>`
const fmt = (x, n = 8) => x.toLocaleString("en-US", { maximumFractionDigits: n })
const label = (x, y, str, anchor = "start", fill = "var(--sub)") =>
  `<text x="${x}" y="${y}" text-anchor="${anchor}" fill="${fill}">${str}</text>`
const sum = (rows) => rows.reduce((a, b) => a + b.qty, 0) / 1e8
const line = (x1, y1, x2, y2, stroke = "var(--grid)", extra = "") =>
  `<path d="M${x1} ${y1} L${x2} ${y2}" stroke="${stroke}" ${extra}/>`

export function drawBook(quote, view, en) {
  data = { quote, view, en }
  render()
}
new ResizeObserver(() => {
  if (data) render()
}).observe(plot)

function render() {
  const { quote: q, view, en } = data
  const w = plot.clientWidth,
    h = plot.clientHeight
  if (!w || !h) return
  const t = (cn, us) => (en ? us : cn)
  const rows = q.rows
  const color = ["var(--buy)", "var(--sell)"]
  if (view) {
    // Render an exact Sankey diagram of each matched fill. The same scale is
    // used on both sides so split fills sum to the desk's allocation.
    if (!q.volume) {
      plot.innerHTML =
        '<div class="empty">' + t("最高买价低于最低卖价，无法成交。", "No matched allocations.") + "</div>"
      return
    }
    const sides = [0, 1].map((side) =>
      rows.filter((r) => r.side === side && r.fill).sort((a, b) => a.id.localeCompare(b.id)),
    )
    const gap = 15
    const mult = (h - 34 - gap * (Math.max(...sides.map((s) => s.length)) - 1)) / q.volume
    const offset = Math.min(w * 0.26, 125)
    const nodes = new Map()
    let bars = "",
      ribbons = ""
    sides.forEach((side, i) => {
      const x = i ? w - offset : offset
      let y = (h - q.volume * mult - gap * (side.length - 1)) / 2
      for (const row of side) {
        const height = row.fill * mult
        const name = String.fromCharCode(65 + row.index)
        nodes.set(row.id, { x, y, name })
        bars += `<rect x="${x - 2}" y="${y}" width="4" height="${Math.max(1, height)}" fill="${color[i]}"/>`
        bars += label(
          x + (i ? 12 : -12),
          y + height / 2 + 4,
          name + "  " + fmt(row.fill / 1e8, w < 540 ? 3 : 6),
          i ? "start" : "end",
          "var(--ink)",
        )
        y += height + gap
      }
    })
    for (const { buy, sell, qty } of q.legs) {
      const a = nodes.get(buy),
        b = nodes.get(sell),
        m = w / 2,
        d = qty * mult
      ribbons += `<path class="ribbon" d="M${a.x} ${a.y} C${m} ${a.y} ${m} ${b.y} ${b.x} ${b.y} v${d} C${m} ${b.y + d} ${m} ${a.y + d} ${a.x} ${a.y + d}Z" fill="url(#ribbon)"><title>${a.name} / ${b.name} · ${fmt(qty / 1e8)} tBTC</title></path>`
      a.y += d
      b.y += d
    }
    plot.innerHTML = svg(
      w,
      h,
      `<defs><linearGradient id="ribbon"><stop stop-color="${color[0]}"/><stop offset="1" stop-color="${color[1]}"/></linearGradient></defs>` +
        ribbons +
        bars,
    )
    return
  }
  const prices = [...new Set(rows.map((r) => r.limit))].sort((a, b) => a - b)
  const spread = prices.at(-1) - prices[0],
    margin = Math.max(1, Math.ceil(spread * 0.085))
  const lo = Math.max(0, prices[0] - margin),
    hi = prices.at(-1) + margin
  const l = 48,
    r = w - 22,
    top = 29,
    b = h - 34
  const peak = Math.max(sum(rows.filter((o) => !o.side)), sum(rows.filter((o) => o.side)))
  const unit = 10 ** Math.floor(Math.log10(peak / 4))
  const dy = unit * [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((step) => step * unit >= peak / 4)
  const x = (p) => l + ((p - lo) * (r - l)) / (hi - lo)
  const y = (v) => b - (v / (4 * dy)) * (b - top)
  const demand = (p) => sum(rows.filter((o) => !o.side && o.limit >= p))
  const supply = (p) => sum(rows.filter((o) => o.side && o.limit <= p))
  let graph = ""
  for (let j = 0; j <= 4; j++) {
    const a = j * dy
    const val = a > 0 && a < 0.001 ? a.toExponential(0) : fmt(a, 5)
    graph += line(l, y(a), r, y(a)) + label(l - 10, y(a) + 4, val, "end")
  }
  const nx = Math.min(w > 700 ? 7 : w > 460 ? 5 : 3, hi - lo)
  for (let j = 0; j <= nx; j++) {
    const p = Math.round(lo + ((hi - lo) * j) / nx)
    graph +=
      line(x(p), top, x(p), b) +
      label(x(p), b + 22, fmt(p * 100), j === 0 ? "start" : j === nx ? "end" : "middle")
  }
  for (let i = 0; i < 2; i++) {
    const f = i ? supply : demand
    let path = "M" + l + " " + y(f(lo))
    for (const price of prices) path += "H" + x(price) + " V" + y(f(price + (i ? 0 : 0.5)))
    path += "H" + r
    graph += `<defs><linearGradient id="shade${i}" x1="0" x2="0" y1="0" y2="1"><stop stop-color="${color[i]}" stop-opacity=".21"/><stop offset="1" stop-color="${color[i]}" stop-opacity=".02"/></linearGradient></defs>
    <path fill="url(#shade${i})" d="${path} V${b} H${l}Z"/><path d="${path}" fill="none" stroke="${color[i]}" stroke-width="2"/>`
  }
  if (q.price) {
    const px = x(q.price),
      py = y(q.volume / 1e8),
      tx = Math.max(l + 38, Math.min(px, r - 38))
    graph += line(px, top - 8, px, b, "#cbd7e7", 'stroke-dasharray="4 4"')
    graph +=
      `<circle cx="${px}" cy="${py}" r="4.4" fill="white" stroke="#1d2737" stroke-width="2"/>
      <rect x="${tx - 37}" y="0" width="74" height="22" rx="2" fill="#dae5f4"/>` +
      label(tx, 15, fmt(q.price * 100), "middle", "#0d1621")
  }
  plot.innerHTML = svg(w, h, graph) + '<div id="cross" hidden></div><div id="values" hidden></div>'
  const tip = plot.querySelector("#values"),
    mark = plot.querySelector("#cross")
  plot.onpointermove = (e) => {
    if (!tip.isConnected) return
    const p = Math.round(
      lo + Math.min(1, Math.max(0, (e.clientX - plot.getBoundingClientRect().left - l) / (r - l))) * (hi - lo),
    )
    tip.hidden = mark.hidden = false
    mark.style.left = x(p) + "px"
    tip.style.left = (x(p) > w / 2 ? Math.max(0, x(p) - 182) : Math.min(w - 166, x(p) + 14)) + "px"
    tip.innerHTML =
      "<b>" +
      fmt(p * 100) +
      ' tUSDC</b><div class="buy">' +
      t("买单量", "Demand") +
      " " +
      fmt(demand(p)) +
      '</div><div class="sell">' +
      t("卖单量", "Supply") +
      " " +
      fmt(supply(p)) +
      "</div>"
  }
  plot.onpointerleave = () => {
    tip.hidden = mark.hidden = true
  }
}
