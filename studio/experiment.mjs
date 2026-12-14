import { prepare, preview } from "./round.mjs"

// Lab orders use the sandbox's six-desk example. Neither the recorded identities
// nor their signed history are used as inputs to a fresh experiment.
export function labOrders() {
  return [
    [0, 12, 672],
    [0, 10, 658],
    [0, 8, 650],
    [1, 9, 631],
    [1, 8, 636],
    [1, 7, 640],
  ].map(([side, quantity, limit]) => ({ side, qty: quantity * 1e8, limit, ceiling: 2500000e6 }))
}

export async function runExperiment(position, progress = () => {}) {
  if (!Number.isInteger(position) || position < 1 || position > 10) throw Error("POSITION")
  const book = labOrders()
  // Crossing order depends on temporary IDs. Pick a five-fill example before
  // signing so that every position, including the tenth, is selectable.
  let session
  for (let attempt = 0; attempt < 32; attempt++) {
    session = preview(book)
    if (session.result.legs.length === 5) break
  }
  if (session.result.legs.length !== 5) throw Error("FILL_COUNT")
  const r = await prepare(book, progress, null, session)
  progress("sign")
  for (let i = 0; i < book.length; i++) await r.vote(i)
  for (const mode of ["short-" + position, "settle", "replay"]) {
    progress(mode)
    await r.execute(mode)
  }
  return r.report()
}
