import { match } from "./match.mjs"

// Deterministic local roles. The market and quant steps never receive a cap,
// a signing capability, or a full session. Keep the original intent IDs fixed
// across candidates so equal remainders are resolved consistently.
export function observe(rows, target) {
  const orders = rows.map(({ side, qty, limit, id, index }) => ({ side, qty, limit, id, index }))
  const before = match(orders)
  if (!orders[target]) throw Error("DESK")
  const total = (side) => orders.reduce((s, o) => s + (o.side === side ? o.qty : 0), 0)
  return { orders, target, before, bids: total(0), asks: total(1) }
}
export function simulate(market) {
  const { orders, target } = market
  const size = orders[target].qty
  const sizes = Array.from({ length: 100 }, (_, n) => Math.floor((size * (n + 1)) / 100))
  return [...new Set(sizes)].filter(Boolean).map((qty) => {
    const result = match(orders.map((o, i) => (i === target ? { ...o, qty } : o)))
    const { quote, fill } = result.rows[target]
    return { qty, quote, fill, result }
  })
}
// No monotonicity assumption. The clearing price, integer allocation and even
// the set of eligible orders can jump between consecutive candidates.
export function assess(candidates, caps) {
  const points = candidates.map((c) => {
    const blocked = c.result.rows.flatMap((r, i) => (r.quote > caps[i] ? [i] : []))
    return { ...c, blocked, ok: c.fill > 0 && blocked.length === 0 }
  })
  const allowed = points.filter((p) => p.ok)
  const best = allowed.slice().sort((a, b) => b.result.volume - a.result.volume || b.qty - a.qty)[0] || null
  return { points, best, count: allowed.length }
}
export function approvePlan(book, rows, index, ceiling) {
  if (!Number.isSafeInteger(ceiling) || ceiling < 1e6 || ceiling > book[index].ceiling || ceiling % 1e6)
    throw Error("CAP")
  if (
    book.length !== rows.length ||
    book.some((o, i) => ["side", "qty", "limit"].some((k) => o[k] !== rows[i][k]))
  )
    throw Error("STALE")
  const caps = book.map((o, i) => (i === index ? ceiling : o.ceiling))
  const { best } = assess(simulate(observe(rows, index)), caps)
  if (!best) throw Error("NO_PLAN")
  const updated = book.map((o, i) => (i === index ? { ...o, qty: best.qty, ceiling } : { ...o }))
  return { book: updated, result: best.result }
}

export const template =
  "side,quantity_tbtc,limit_tusdc,cap_tusdc\r\nbuy,6,66000,300000\r\nbuy,4,65000,400000\r\nsell,8,64000,600000\r\n"
export function parseOrders(text) {
  if (typeof text !== "string" || text.length > 4096) throw Error("FILE")
  const [first, ...lines] = text
    .trim()
    .replace(/^\uFEFF/, "")
    .split(/\r?\n/)
  if (first.trim().toLowerCase() !== template.split("\r")[0]) throw Error("HEADER")
  if (lines.length < 3 || lines.length > 8) throw Error("COUNT")
  const book = lines.map((line, i) => {
    const parts = line.split(",").map((x) => x.trim().toLowerCase())
    const [s, q, p, c] = parts
    const fail = () => {
      throw Error("ROW " + (i + 2))
    }
    if (
      parts.length !== 4 ||
      !["buy", "sell"].includes(s) ||
      !/^\d{1,3}(\.\d{1,8})?$/.test(q) ||
      !/^\d{1,6}$/.test(p) ||
      !/^\d{1,9}$/.test(c)
    )
      fail()
    const [whole, fraction = ""] = q.split(".")
    const qty = Number(whole) * 1e8 + Number(fraction.padEnd(8, "0"))
    if (!qty || qty > 100e8 || +p % 100 || +p < 100 || +p > 500000 || +c < 1 || +c > 1e8) fail()
    return { side: Number(s === "sell"), qty, limit: +p / 100, ceiling: +c * 1e6 }
  })
  const buyers = book.filter((o) => !o.side).length,
    sellers = book.length - buyers
  if (buyers < 2 || buyers > 4 || sellers < 1 || sellers > 4) throw Error("SIDES")
  return book
}
