// Project a twisted wire torus and route the actual allocated desks to it.
const canvas = document.querySelector("#mesh")
const ctx = canvas.getContext("2d")
const tau = 2 * Math.PI,
  sin = Math.sin,
  cos = Math.cos
let w,
  h,
  r,
  edges = [],
  phase = "idle",
  last = 0
const reduce = matchMedia("(prefers-reduced-motion: reduce)")
export function sizeMesh(mode) {
  if (mode) phase = mode
  const box = canvas.getBoundingClientRect()
  if (!box.width) return
  const ratio = Math.min(devicePixelRatio, 2)
  w = box.width
  h = box.height
  r = Math.min(w * 0.133, h * 0.395)
  canvas.width = w * ratio
  canvas.height = h * ratio
  ctx.setTransform(ratio, 0, 0, ratio, (w * ratio) / 2, (h * ratio) / 2)
  edges = [...document.querySelectorAll(".desk")].map((el, i) => {
    const b = el.getBoundingClientRect(),
      side = el.parentNode.id === "buys" ? -1 : 1
    return {
      x: (side < 0 ? b.right : b.left) - box.x - w / 2,
      y: b.y + b.height / 2 - box.y - h / 2,
      side,
      p: Number(el.dataset.p),
      seed: i * 0.33,
    }
  })
  draw(performance.now() * 0.001)
}
function draw(t) {
  if (!w) return
  ctx.clearRect(-w / 2, -h / 2, w, h)
  ctx.globalCompositeOperation = "lighter"
  const problem = phase === "short" || phase === "alter" || phase === "blocked"
  const mint = problem ? "255,151,76" : "57,232,166",
    blue = problem ? "254,181,81" : "86,169,255"
  const glow = ctx.createRadialGradient(0, 0, 0, 0, 0, 1.45 * r)
  glow.addColorStop(0, "rgba(" + mint + ",.25)")
  glow.addColorStop(1, "rgba(" + mint + ",0)")
  ctx.fillStyle = glow
  ctx.fillRect(-2 * r, -2 * r, 4 * r, 4 * r)
  ctx.lineWidth = 0.6
  for (let j = 0; j < 96; j++) {
    const a = (tau * j) / 96
    ctx.strokeStyle = "rgba(147,222,204," + (j % 4 ? 0.16 : 0.38) + ")"
    ctx.beginPath()
    ctx.moveTo(r * 1.12 * cos(a), r * 1.12 * sin(a))
    ctx.lineTo(r * (j % 4 ? 1.14 : 1.18) * cos(a), r * (j % 4 ? 1.14 : 1.18) * sin(a))
    ctx.stroke()
  }
  const speed = phase === "busy" ? 0.64 : phase === "settle" ? 0.42 : 0.21
  for (const { x, y, side, p, seed } of edges) {
    const color = side === 1 ? blue : mint
    const d = Math.min(Math.abs(x) * 0.69, r * 0.63) * side
    const spread = Math.max(3, Math.sqrt(p) * r * 0.19)
    const curve = (u, v) => {
      const a = 1 - u
      return [
        x * (a * a * a + 1.6 * a * a * u) + d * (u * u * u + 3 * u * u * a) + x * 0.65 * 1.4 * a * a * u,
        y * (a * a * a + 3 * a * a * u) + v * spread * (sin(u * 3.2) + 0.15) + y * 0.23 * u * u,
      ]
    }
    for (let j = -6; j <= 6; j++) {
      ctx.beginPath()
      for (let k = 0; k <= 36; k++) ctx.lineTo(...curve(k / 36, j / 6))
      ctx.strokeStyle = "rgba(" + color + "," + (p ? 0.12 + 0.09 * cos(j * 2 + t * 1.4) : 0.025) + ")"
      ctx.stroke()
    }
    if (!p) continue
    for (let j = 0; j < 6; j++) {
      const u = (t * speed + seed + j * 0.369) % 1,
        v = sin(j * 42)
      const [px, py] = curve(u, v)
      ctx.strokeStyle = "rgba(" + color + ",.63)"
      ctx.beginPath()
      ctx.moveTo(...curve(Math.max(0, u - 0.052), v))
      ctx.lineTo(px, py)
      ctx.stroke()
      ctx.beginPath()
      ctx.arc(px, py, j % 2 ? 0.95 : 1.5, 0, tau)
      ctx.fillStyle = "rgba(" + color + ",.94)"
      ctx.fill()
    }
  }
  const point = (a, b) => {
    const z = 0.3 * sin(b) + 0.12 * cos(a * 3 - t * 0.5)
    const len = 0.68 + 0.25 * cos(b) + 0.045 * sin(3 * a + t * 0.6)
    const scale = r / (1 - z * 0.22)
    return [scale * (len * cos(a) + z * 0.14), scale * (len * sin(a) * 0.93 + z * 0.31)]
  }
  for (let i = 0; i < 136; i++) {
    const a = (tau * i) / 136 + t * 0.08
    ctx.beginPath()
    for (let j = 0; j <= 48; j++) {
      const b = (j * tau) / 48 + t * 0.24
      ctx.lineTo(...point(a + 0.35 * sin(b + 0.75) + 0.07 * sin(3 * a + t * 0.5), b))
    }
    const lum = 0.16 + 0.13 * cos(3 * a + t * 0.69) + 0.05
    ctx.strokeStyle = "rgba(" + (cos(a) > 0.1 ? blue : mint) + "," + lum + ")"
    ctx.stroke()
  }
  for (let i = 0; i < 9; i++) {
    ctx.beginPath()
    for (let j = 0; j <= 120; j++) {
      const a = (tau * j) / 120
      ctx.lineTo(...point(a, 3 * a + (i * tau) / 9 - t * 0.5))
    }
    ctx.strokeStyle = "rgba(190,254,226,.25)"
    ctx.stroke()
  }
  ctx.globalCompositeOperation = "source-over"
}
function tick(now) {
  if (!reduce.matches && now - last > 41 && !document.hidden && canvas.offsetWidth) {
    draw(now * 0.001)
    last = now
  }
  requestAnimationFrame(tick)
}
new ResizeObserver(() => sizeMesh()).observe(canvas)
requestAnimationFrame(tick)
