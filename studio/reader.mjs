import sample from "./build/desk.json"
import { deskReader } from "./desk-ui.mjs"
let en = new URLSearchParams(location.search).get("lang") === "en"
let prior = {},
  cleanup
const t = (cn, us) => (en ? us : cn)
function draw() {
  cleanup?.()
  document.documentElement.lang = en ? "en" : "zh-CN"
  document.title = t("CipherMesh · 单方核验器", "CipherMesh · Desk verifier")
  document.getElementById("lang").textContent = t("EN", "中")
  document.getElementById("local").textContent = t("离线核验器", "Offline verifier")
  document.getElementById("note").textContent = t(
    "拖入单方 JSON，文件只在本机核验。此核验器不含完整订单簿、签署工具或证明生成密钥。",
    "Drop a desk JSON file for local verification. The reader contains no full order book, signer or proving key.",
  )
  cleanup = deskReader({
    root: document.getElementById("deskProof"),
    t,
    samples: [sample],
    source: t("示例凭证", "Example proof"),
    prior,
    remember: (s) => (prior = s),
  })
}
document.getElementById("lang").onclick = () => {
  en = !en
  draw()
}
draw()
