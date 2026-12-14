const el = id => document.getElementById(id)
const fmt = x => x.toLocaleString("en-US", {maximumFractionDigits: 8})
const abi = ethers.AbiCoder.defaultAbiCoder()
const hash = (types, args) => ethers.keccak256(abi.encode(types, args))
const root = leaves => hash(["bytes32[]"], [leaves])
const domain = {name:data.DOMAIN_NAME, version:data.DOMAIN_VERSION, chainId:31337,
  verifyingContract:"0x" + "33".repeat(20)}
const types = {UserAllocationApprovalV2:data.TYPES.UserAllocationApprovalV2}
const wallets = Array.from({length:3}, () => ethers.Wallet.createRandom())
let cn = false, signed = [], changed = false
const t = (en, zh) => cn ? zh : en
const current = () => data.cases[el("size").value + "-" + el("price").value]

// Commit to the replay and its participants. No verifier or onchain permit is simulated.
function approvals(c) {
  const owners = wallets.map(w => w.address)
  const batchHash = ethers.id(JSON.stringify(["offline-preview-v1", owners, c]))
  const leaves = c.legs.map((leg,i) => hash(
    ["bytes32","bytes32","uint256","bytes32","bytes32","uint256","uint256","uint256"],
    [ethers.id(data.FILL_TYPE),batchHash,i,...leg]))
  return c.rows.map(({id,side,fill,cap},i) => ({
    batchHash, owner:owners[i], side,
    allocationDigest:root(leaves.filter((_,j) => c.legs[j][side] === id)),
    baseDebitAtoms:side ? fill : 0, baseCreditAtoms:side ? 0 : fill,
    quoteDebitAtoms:side ? 0 : fill*c.price, quoteCreditAtoms:side ? fill*c.price : 0,
    maxPayAtoms:cap, minReceiveAtoms:0, nonce:1, deadline:0
  }))
}

function evidence(c) {
  const approvals = signed.map(({message,signature}, i) => {
    const candidate = {...message}
    if (changed && i === 0) candidate.quoteDebitAtoms++
    const recovered = ethers.verifyTypedData(domain, types, candidate, signature)
    return {original:message, candidate, signature, recovered, valid:recovered === wallets[i].address}
  })
  return {mode:"offline-preview-v1", domain, types, replay:c, approvals}
}

function render() {
  document.documentElement.lang = cn ? "zh-CN" : "en"
  const c = current(), packet = evidence(c)
  const count = packet.approvals.filter(a => a.valid).length
  const active = !!signed.length
  const labels = {
    mode:t("● OFFLINE DEMO","● 离线演示"), lang:t("中文","EN"),
    headline:t("What did each desk approve?","每家机构究竟授权了什么？"),
    lead:t("Two buyers. One seller. Match their orders, then test whether a one-unit change can pass the signature check.",
      "两家买方，一家卖方。先按比例撮合，再试试改动一个最小单位后，原签名还能否通过验证。"),
    supply:t("Sell size","卖出数量"), amount:el("size").value+" tBTC", ask:t("Ask","卖方限价"),
    reset:t("Reset","重置"),clear:t("CLEARING PRICE","统一撮合价"),rate:c.price ? fmt(c.price*100) : "—",
    vol:t("MATCHED · tBTC","撮合量 · tBTC"),volume:fmt(c.volume/1e8),
    value:t("QUOTE · tUSDC","对价 · tUSDC"),total:fmt(c.volume*c.price/1e6),
    remaining:t("UNFILLED · tBTC","未撮合 · tBTC"),left:fmt((c.rows.reduce((s,r)=>s+r.qty,0)-2*c.volume)/1e8),
    sign:active ? t("Clear signatures","清除签名") : t("Sign for 3 desks","模拟三方签名"),
    change:changed ? t("Restore amount","恢复原金额") : t("Alter A’s debit +1","A 扣款加 1 单位"),
    save:t("Export JSON","导出 JSON"),inspect:t("Inspect replay & signature evidence","查看回放数据与签名证据"),
    scope:t("Synthetic orders · 24 precomputed V2 matcher scenarios. Three temporary keys sign EIP-712 allocations in this browser. Demo batch hash, expired deadline. No wallet connection, proof generation, permit or settlement.",
      "模拟订单 · 24 组 V2 撮合器预计算结果。浏览器内三个临时密钥签署 EIP-712 分配，使用演示批次哈希和已过期时间。未连接钱包、生成证明、签发许可或执行结算。")
  }
  for(const [id,text] of Object.entries(labels)) el(id).textContent = text
  c.rows.forEach((r,i) => {
    const name = (r.side ? t("SELL","卖方") : t("BUY","买方"))+" · "+ "ABC"[i]
    const desk = el("desk"+i)
    desk.innerHTML = '<div class="mono mint"></div><b></b><small></small>'
    desk.firstChild.textContent = name+"  /  "+fmt(r.limit*100)
    desk.children[1].textContent = fmt(r.fill/1e8)+" / "+r.qty/1e8+" tBTC"
    desk.lastChild.textContent = (r.side ? t("Receive ","收取 ") : t("Pay ","支付 "))+
      fmt((r.fill*c.price+(i===0 && changed ? 1 : 0))/1e6)+" tUSDC"
    desk.lastChild.className = i===0 && changed ? "bad" : ""
    if(i<2) el("lines").children[i].setAttribute("stroke-width",r.fill/1e8*6)
  })
  el("status").className = !c.volume || (active && count<3) ? "bad" : "mint"
  el("status").textContent = !c.volume ? t("No match","无成交") : active ?
    count + t(" / 3 signatures valid"," / 3 份签名有效") : t("Awaiting allocation signatures","等待分配签名")
  el("reason").textContent = !c.volume ? t("The ask exceeds both bids. Lower it to 64,000.","卖方限价高于双方买价。调回 64,000 即可撮合。") :
    changed ? t("A’s debit rose by 0.000001 tUSDC. Its signature fails.","A 多扣 0.000001 tUSDC，原签名验证失败。") :
    active ? t("All three amounts match. Try changing A’s payment.","三份签名均通过。试着改动 A 的扣款。") :
    t("Changing the order clears all signatures.","调整订单后需重新签名。")
  el("sign").disabled = !c.volume
  el("change").disabled = el("save").disabled = !active
  el("record").textContent = JSON.stringify(packet,null,2)
}
function clearSignatures() {
  signed = []
  changed = false
  render()
}
el("size").oninput = el("price").onchange = clearSignatures
el("reset").onclick = () => {
  el("size").value = 8
  el("price").value = 640
  clearSignatures()
}
el("lang").onclick = () => {cn = !cn; render()}
el("sign").onclick = () => {
  if(signed.length) return clearSignatures()
  signed = approvals(current()).map((message,i) => ({
    message, signature:wallets[i].signingKey.sign(ethers.TypedDataEncoder.hash(domain,types,message)).serialized
  }))
  render()
}
el("change").onclick = () => {changed = !changed; render()}
el("save").onclick = () => {
  const link = document.createElement("a")
  link.href = URL.createObjectURL(new Blob([el("record").textContent],{type:"application/json"}))
  link.download = "CipherMesh-"+(changed ? "altered" : "signed")+".json"
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),1000)
}
render()
