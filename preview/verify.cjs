// Validate against locally regenerated scenarios, never the schema supplied by the file.
const {execFileSync} = require("node:child_process")
const {readFileSync} = require("node:fs")
const {join} = require("node:path")
const assert = require("node:assert/strict")
const {isDeepStrictEqual} = require("node:util")
const ethers = require("ethers")
const data = JSON.parse(execFileSync(process.env.PYTHON || "python", [join(__dirname,"build.py"),"--json"]))
const domain = {name:data.DOMAIN_NAME,version:data.DOMAIN_VERSION,chainId:31337,verifyingContract:"0x"+"33".repeat(20)}
const types = {UserAllocationApprovalV2:data.TYPES.UserAllocationApprovalV2}
const hash = (types,values) => ethers.keccak256(ethers.AbiCoder.defaultAbiCoder().encode(types,values))

function verify(packet) {
  assert.equal(packet.mode,"offline-preview-v1")
  assert.deepEqual(packet.domain,domain)
  assert.deepEqual(packet.types,types)
  const replay = Object.values(data.cases).find(c=>isDeepStrictEqual(c,packet.replay))
  assert(replay?.volume,"Unknown or unmatched replay")
  const owners = packet.approvals.map(a=>ethers.getAddress(a.original.owner))
  assert.equal(owners.length,3)
  assert.equal(new Set(owners).size,3)
  const batchHash = ethers.id(JSON.stringify([packet.mode,owners,replay]))
  const leaves = replay.legs.map((leg,index)=>hash(
    ["bytes32","bytes32","uint256","bytes32","bytes32","uint256","uint256","uint256"],
    [ethers.id(data.FILL_TYPE),batchHash,index,...leg]))
  return packet.approvals.map(({original,candidate,signature},i)=>{
    const row = replay.rows[i]
    const mine = replay.legs.map((leg,j)=>leg[row.side]===row.id ? j : -1).filter(j=>j>=0)
    const quote = mine.reduce((s,j)=>s+replay.legs[j][4],0)
    const base = mine.reduce((s,j)=>s+replay.legs[j][2],0)
    assert.deepEqual(original,{
      batchHash,owner:owners[i],side:row.side,nonce:1,deadline:0,
      allocationDigest:hash(["bytes32[]"],[mine.map(j=>leaves[j])]),
      baseDebitAtoms:row.side ? base : 0,baseCreditAtoms:row.side ? 0 : base,
      quoteDebitAtoms:row.side ? 0 : quote,quoteCreditAtoms:row.side ? quote : 0,
      maxPayAtoms:row.cap,minReceiveAtoms:0
    })
    const recover = msg=>ethers.verifyTypedData(domain,types,msg,signature)
    assert.equal(recover(original),owners[i],"Original signature mismatch")
    return recover(candidate)===owners[i] && isDeepStrictEqual(original,candidate)
  })
}

module.exports = verify
if(require.main===module){
  try{
    const checks = verify(JSON.parse(readFileSync(process.argv[2],"utf8")))
    checks.forEach((ok,i)=>console.log("ABC"[i],ok?"MATCH":"MISMATCH"))
    if(!checks.every(Boolean)) process.exitCode=1
  }catch(e){
    console.error("Rejected evidence:",e.message)
    process.exitCode=2
  }
}
