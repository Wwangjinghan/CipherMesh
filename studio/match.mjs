// Quantities in satoshis, prices in quote atoms per satoshi. Keep all
// settlement arithmetic integral, including residual pro-rata allocation.
export function match(orders) {
  const sorted = [...orders].sort((a, b) => (a.id < b.id ? -1 : 1))
  const at = (price, side) =>
    sorted.filter((o) => o.side === side && (side ? o.limit <= price : o.limit >= price))
  const sum = (rows) => rows.reduce((a, b) => a + b.qty, 0)
  const prices = [...new Set(sorted.map((o) => o.limit))].sort((a, b) => a - b)
  const scores = prices.map((p) => Math.min(sum(at(p, 0)), sum(at(p, 1))))
  const volume = Math.max(...scores)
  const price = volume
    ? Math.floor((prices[scores.indexOf(volume)] + prices[scores.lastIndexOf(volume)]) / 2)
    : 0
  const shares = new Map(sorted.map((o) => [o.id, 0]))
  function split(side) {
    const group = at(price, side)
    const total = BigInt(sum(group))
    let spare = volume
    const remainders = group.map((o) => {
      const product = BigInt(o.qty) * BigInt(volume)
      const q = Number(product / total)
      shares.set(o.id, q)
      spare -= q
      return { id: o.id, r: product % total }
    })
    remainders
      .sort((a, b) => Number(b.r - a.r))
      .slice(0, spare)
      .forEach(({ id }) => shares.set(id, shares.get(id) + 1))
    return group.map((o) => ({ id: o.id, left: shares.get(o.id) })).filter((o) => o.left)
  }
  const legs = []
  if (volume) {
    const buys = split(0),
      sells = split(1)
    while (buys.length && sells.length) {
      const buy = buys[0],
        sell = sells[0],
        qty = Math.min(buy.left, sell.left)
      legs.push({ buy: buy.id, sell: sell.id, qty })
      if (!(buy.left -= qty)) buys.shift()
      if (!(sell.left -= qty)) sells.shift()
    }
    if (buys.length || sells.length) throw Error("Conservation failure")
  }
  return {
    volume,
    price,
    legs,
    rows: orders.map((o) => ({ ...o, fill: shares.get(o.id), quote: shares.get(o.id) * price })),
  }
}
