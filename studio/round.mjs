import {
  Wallet,
  hexlify,
  Signature,
  TypedDataEncoder as Typed,
  AbiCoder,
  keccak256,
  id,
  toBeHex,
  getAddress,
  getCreateAddress,
  randomBytes,
  recoverAddress,
} from "ethers"
import { machine, artifacts, requireThat as check, chainId } from "./vm.mjs"
import { match } from "./match.mjs"
import { groth16 } from "snarkjs"
import wasm from "./build/Budget_js/Budget.wasm"
import zkey from "./build/budget.zkey"

const version = "ciphermesh:studio:1"
const keyId = keccak256(artifacts.verifier.bytecode)
const inputs = artifacts.settlement.abi.find((f) => f.name === "settleBatch").inputs
const schema = Object.fromEntries(
  inputs
    .filter((i) => i.components)
    .map((i) => [
      i.internalType.split(".").pop().replace("[]", ""),
      i.components.map(({ name, type }) => ({ name, type })),
    ]),
)
const hash = (types, items) => keccak256(AbiCoder.defaultAbiCoder().encode(types, items))
const root = (leaves) => hash(["bytes32[]"], [leaves])
const struct = (name, data) => Typed.hashStruct(name, { [name]: schema[name] }, data)
const intentTag = id("IntentIdV2(address owner,bytes32 pairId,uint256 nonce)")
// The trusted reconstruction is always the left operand. Ignore object key
// ordering only. Reject extra fields, reordered arrays and changed types.
function eq(x, y) {
  if (x === y) return true
  if (!x || !y || typeof x !== "object" || typeof y !== "object" || Array.isArray(x) !== Array.isArray(y))
    return false
  const fields = Object.keys(x)
  return fields.length === Object.keys(y).length && fields.every((k) => Object.hasOwn(y, k) && eq(x[k], y[k]))
}
const range = (x, min, max) => Number.isSafeInteger(x) && x >= min && x <= max
const fresh = () => new Wallet(hexlify(randomBytes(32)))
const pause = () => new Promise((r) => setTimeout(r, 0))

export function validate(book) {
  check(Array.isArray(book) && range(book.length, 3, 8), "BOOK")
  const count = book.filter((r) => r.side === 0).length
  check(count >= 2 && count <= 4 && range(book.length - count, 1, 4), "SIDES")
  for (const o of book) {
    check([0, 1].includes(o.side) && range(o.qty, 1, 100e8) && range(o.limit, 1, 5000), "ORDER")
  }
}

function orderRows(book, desks, pairId) {
  return book.map(({ side, limit, qty }, i) => ({
    side,
    limit,
    qty,
    index: i,
    owner: desks[i],
    id: hash(["bytes32", "address", "bytes32", "uint256"], [intentTag, desks[i], pairId, 1]),
  }))
}

export function preview(book, existing = null) {
  validate(book)
  const wallets = existing ?? Array.from({ length: book.length + 2 }, fresh)
  check(wallets.length === book.length + 2, "WALLETS")
  const token = (nonce) => getCreateAddress({ from: wallets[0].address, nonce })
  const pairId = hash(
    ["bytes32", "uint256", "address", "address"],
    [id("CIPHERMESH_PRIVATE_SETTLEMENT_PAIR_V2"), chainId, token(0), token(1)],
  )
  const result = match(
    orderRows(
      book,
      wallets.slice(2).map((w) => w.address),
      pairId,
    ),
  )
  return { result, wallets }
}

export async function prepare(book, progress = () => {}, tape = null, session = null) {
  validate(book)
  const wallets = tape ? [] : (session ?? preview(book)).wallets
  const owners = tape ? tape.owners : wallets.map((w) => w.address)
  check(
    owners.length === book.length + 2 &&
      owners.every((o) => o === getAddress(o)) &&
      new Set(owners).size === owners.length,
    "OWNERS",
  )
  const [admin, service, ...desks] = owners
  const now = tape ? tape.now : Math.floor(Date.now() / 1000)
  check(range(now, 1e9, 1e10), "TIME")
  const packet = {
    version,
    keyId,
    now,
    owners,
    book: book.map(({ side, qty, limit }) => ({ side, qty, limit })),
    proofs: [],
    signatures: [],
    votes: [],
    steps: [],
  }
  function sign(owner, digest) {
    const sig = tape
      ? tape.signatures[packet.signatures.length]
      : wallets[owners.indexOf(owner)].signingKey.sign(digest).serialized
    check(recoverAddress(digest, sig) === owner && Signature.from(sig).serialized === sig, "SIGNATURE")
    packet.signatures.push(sig)
    return sig
  }
  progress("vm")
  await pause()
  const vm = await machine(now, owners, sign)
  const { btc, usd, house, gate } = vm
  const domain = { name: "CipherMeshPrivateSettlement", version: "2", chainId, verifyingContract: house.to }
  const digest = (k, obj) => Typed.hash(domain, { [k]: schema[k] }, obj)
  const pairId = await house.read("pairId")
  const pair = { pairId, baseToken: btc.to, quoteToken: usd.to }
  const deadline = now + 3600
  const result = match(orderRows(packet.book, desks, pairId))
  if (session) check(eq(session.result, result), "PREVIEW")
  check(result.volume > 0, "NO_CROSS")
  const ordered = [...result.rows].sort((a, b) => (a.id < b.id ? -1 : 1))
  const batchId = id(version + pairId + ordered.map((r) => r.id).join(""))
  const intents = [],
    intentSigs = [],
    proofs = [],
    checks = []
  for (const [i, row] of ordered.entries()) {
    const { index, owner, quote, qty, limit, side } = row
    progress("proof", i, index)
    await pause()
    let item
    if (tape) {
      item = tape.proofs[i]
    } else {
      const ceiling = book[index].ceiling
      check(range(ceiling, 1, 1e14) && quote <= ceiling, "CAP " + index)
      const salt = BigInt("0x" + Array.from(randomBytes(30), (n) => n.toString(16).padStart(2, "0")).join(""))
      const { proof: p, publicSignals } = await groth16.fullProve(
        {
          desk: BigInt(owner).toString(),
          amount: String(quote),
          ceiling: String(ceiling),
          salt: String(salt),
        },
        wasm,
        zkey,
        undefined,
        undefined,
        { singleThread: true },
      )
      item = [
        publicSignals[0],
        ...p.pi_a.slice(0, 2),
        ...p.pi_b[0].slice().reverse(),
        ...p.pi_b[1].slice().reverse(),
        ...p.pi_c.slice(0, 2),
      ]
    }
    check(
      Array.isArray(item) &&
        item.length === 9 &&
        item.every((x) => typeof x === "string" && /^(0|[1-9]\d{0,76})$/.test(x)),
      "PROOF_FORMAT",
    )
    const [commitment, ax, ay, b0, b1, b2, b3, cx, cy] = item
    const signals = [commitment, quote, owner]
    const ok = await gate.read("verifyProof", [
      [ax, ay],
      [
        [b0, b1],
        [b2, b3],
      ],
      [cx, cy],
      signals,
    ])
    check(ok, "GROTH16")
    packet.proofs.push(item)
    const policyHash = toBeHex(BigInt(commitment), 32)
    const intent = {
      intentId: row.id,
      owner,
      ...pair,
      side,
      quantityBaseAtoms: qty,
      limitPriceQuoteAtomsPerBaseAtom: limit,
      maxPayAtoms: side ? qty : qty * limit,
      minReceiveAtoms: 0,
      nonce: 1,
      deadline: deadline + 60,
      policyHash,
    }
    const intentDigest = digest("IntentV2", intent)
    intents.push(intent)
    intentSigs.push(sign(owner, intentDigest))
    // Studio attests to the notional circuit only. The V2 signal is a side code.
    const proofDigest = hash(["uint256[8]"], [item.slice(1)])
    const evidence = {
      intentId: row.id,
      proofDigest,
      manifestDigest: id(version),
      circuitVersionHash: keyId,
      modelVersionHash: id("No ML: notional ceiling"),
      publicInstancesDigest: hash(["uint256[3]"], [signals]),
      signal: side + 1,
      verifierBuildHash: keyId,
      verificationRecordDigest: id(keyId + proofDigest + intentDigest),
      verifiedAt: now,
      expiresAt: deadline + 60,
    }
    proofs.push(evidence)
    checks.push({
      intentId: row.id,
      intentDigest,
      proofEvidenceDigest: struct("ProofEvidenceV2", evidence),
      recoveredSigner: owner,
      signal: side + 1,
      side,
      quantityBaseAtoms: qty,
      limitPriceQuoteAtomsPerBaseAtom: limit,
      nonce: 1,
      intentDeadline: intent.deadline,
      policyHash,
      policyVersionHash: keyId,
      outcome: 1,
    })
    progress("verified", i, index)
  }
  const fills = result.legs.map(({ buy, sell, qty }, fillIndex) => ({
    batchId,
    fillIndex,
    buyIntentId: buy,
    sellIntentId: sell,
    quantityBaseAtoms: qty,
    priceQuoteAtomsPerBaseAtom: result.price,
    quoteAmountAtoms: qty * result.price,
  }))
  const leaves = fills.map((f) => struct("FillV2", f))
  const batch = {
    batchId,
    ...pair,
    clearingPriceQuoteAtomsPerBaseAtom: result.price,
    totalBaseAtoms: result.volume,
    fillsHash: root(leaves),
    intentRoot: root(checks.map((c) => c.intentDigest)),
    proofEvidenceRoot: root(checks.map((c) => c.proofEvidenceDigest)),
    intentCheckRoot: root(checks.map((c) => struct("IntentCheckV2", c))),
    deadline,
    matcherVersion: id("V2 integer pro-rata"),
  }
  const batchHash = digest("BatchV2", batch)
  check((await house.read("hashBatch", [batch])) === batchHash, "BATCH_DIGEST")
  const allocations = ordered.map(({ id, side, owner, fill, quote }, i) => ({
    batchHash,
    owner,
    side,
    baseDebitAtoms: side ? fill : 0,
    baseCreditAtoms: side ? 0 : fill,
    quoteDebitAtoms: side ? 0 : quote,
    quoteCreditAtoms: side ? quote : 0,
    allocationDigest: root(
      leaves.filter((_, j) => [fills[j].buyIntentId, fills[j].sellIntentId].includes(id)),
    ),
    maxPayAtoms: intents[i].maxPayAtoms,
    minReceiveAtoms: 0,
    nonce: 2,
    deadline: deadline + 60,
  }))
  const votes = Array(ordered.length).fill(null)
  let args = null,
    settled = false
  const snapshots = []
  for (const { owner, side, qty, limit } of ordered)
    await (side ? btc : usd).tx(admin, "transfer", [owner, side ? qty : qty * limit])
  async function vote(index) {
    const i = ordered.findIndex((r) => r.index === index)
    check(i >= 0 && !votes[i], "VOTE")
    const { owner, side, fill, quote } = ordered[i]
    const sig = sign(owner, digest("UserAllocationApprovalV2", allocations[i]))
    await (side ? btc : usd).tx(owner, "approve", [house.to, side ? fill : quote])
    packet.votes.push(index)
    votes[i] = sig
    if (votes.every(Boolean)) {
      const permit = {
        batchHash,
        proofEvidenceRoot: batch.proofEvidenceRoot,
        intentCheckRoot: batch.intentCheckRoot,
        policyHash: keyId,
        verifierEpoch: 1,
        permitNonce: 3,
        issuedAt: now,
        deadline: deadline + 60,
      }
      args = [
        batch,
        intents,
        intentSigs,
        proofs,
        checks,
        fills,
        allocations,
        votes,
        permit,
        sign(service, digest("BatchPermitV2", permit)),
      ]
    }
    return sig
  }
  // A fill pays quote first, then delivers base. A desk can pay several times.
  // Set its allowance to the cumulative amount through the requested transfer
  // minus ONE atom of the paying token. Earlier calls must still succeed.
  function faultAt(n) {
    const fill = fills[Math.floor((n - 1) / 2)]
    const quote = n % 2 === 1
    const field = quote ? "buyIntentId" : "sellIntentId"
    const payer = ordered.find((r) => r.id === fill[field])
    const due = fills
      .slice(0, fill.fillIndex + 1)
      .reduce(
        (sum, item) =>
          sum + (item[field] === payer.id ? (quote ? item.quoteAmountAtoms : item.quantityBaseAtoms) : 0),
        0,
      )
    return { token: quote ? usd : btc, owner: payer.owner, due, full: quote ? payer.quote : payer.fill }
  }
  async function execute(mode) {
    const count = fills.length * 2
    const n =
      mode === "short"
        ? count
        : typeof mode === "string" && /^short-[1-9][0-9]?$/.test(mode)
          ? Number(mode.slice(6))
          : 0
    check(
      args &&
        packet.steps.length < 8 &&
        !packet.steps.includes(mode) &&
        (settled ? mode === "replay" : mode === "alter" || mode === "settle" || range(n, 1, count)),
      "PHASE",
    )
    const fault = n ? faultAt(n) : null
    if (fault) await fault.token.tx(fault.owner, "approve", [house.to, fault.due - 1])
    const before = await vm.snapshot(desks)
    const candidate = structuredClone(args)
    if (mode === "alter") candidate[6][ordered.findIndex((r) => !r.side && r.fill)].quoteDebitAtoms++
    const receipt = await house.tx(admin, "settleBatch", candidate, true)
    const after = await vm.snapshot(desks)
    const expected = {
      alter: "InvalidAllocation",
      short: "ERC20InsufficientAllowance",
      replay: "BatchReplay",
      settle: null,
    }
    check(
      receipt.reason === expected[fault ? "short" : mode] && receipt.status === Number(mode === "settle"),
      "UNEXPECTED " + String(receipt.reason),
    )
    if (mode === "settle") {
      check(receipt.trace.length === 2 * fills.length && receipt.trace.every((c) => c.ok), "TRANSFER_TRACE")
      for (const { index, fill, side, quote } of result.rows) {
        const a = after[index],
          b = before[index]
        check(
          a.btc - b.btc === (side ? -fill : fill) &&
            a.usd - b.usd === (side ? quote : -quote) &&
            a.btcAllowance === 0 &&
            a.usdAllowance === 0,
          "BALANCE",
        )
      }
      check(!after.at(-1).btc && !after.at(-1).usd, "RESIDUE")
      settled = true
    } else {
      check(eq(before, after) && receipt.logs.length === 0, "ROLLBACK")
      if (fault) {
        const end = receipt.trace.at(-1)
        check(
          receipt.innerTransfers === n - 1 &&
            receipt.trace.length === n &&
            end.ok === false &&
            end.from === fault.owner &&
            end.asset === (n % 2 ? "tUSDC" : "tBTC"),
          "TRANSFER_TRACE",
        )
        await fault.token.tx(fault.owner, "approve", [house.to, fault.full])
      }
    }
    check(Number(await house.read("batchStatus", [batchId])) === Number(settled), "STATUS")
    for (const { owner } of ordered) {
      check((await house.read("usedIntentNonce", [owner, 1])) === settled, "INTENT_NONCE")
      check((await house.read("usedAllocationNonce", [owner, 2])) === settled, "APPROVAL_NONCE")
    }
    check((await house.read("usedPermitNonce", [service, 3])) === settled, "PERMIT_NONCE")
    packet.steps.push(mode)
    const snap = { mode, before, after, receipt }
    snapshots.push(snap)
    return snap
  }
  function report() {
    check(settled, "UNSETTLED")
    return { ...packet, batchHash, snapshots, receipts: vm.receipts }
  }
  // An allowlist, never a filtered copy of the full transcript. Preserve the
  // contract's flat, ordered roots with digests in place of other desks.
  function disclose(index) {
    check(settled, "UNSETTLED")
    const position = ordered.findIndex((o) => o.index === index)
    check(position >= 0, "DESK")
    return structuredClone({
      version: "ciphermesh:desk:1",
      contract: house.to,
      batch,
      position,
      siblings: checks.flatMap((c, j) => (j === position ? [] : [[c.intentDigest, c.proofEvidenceDigest]])),
      intent: intents[position],
      intentSignature: intentSigs[position],
      allocation: allocations[position],
      approvalSignature: votes[position],
      proof: packet.proofs[position],
    })
  }
  return {
    vote,
    execute,
    report,
    disclose,
    result,
    batchHash,
    proofs: packet.proofs,
    ordered,
    snapshots,
    contract: house.to,
    receipts: vm.receipts,
  }
}

export async function audit(file, progress) {
  check(file?.version === version && file.keyId === keyId, "VERSION")
  validate(file.book)
  check(
    Array.isArray(file.owners) &&
      Array.isArray(file.proofs) &&
      file.proofs.length === file.book.length &&
      Array.isArray(file.signatures) &&
      file.signatures.length <= 64 &&
      file.signatures.every((s) => typeof s === "string" && /^0x[0-9a-f]{130}$/.test(s)) &&
      Array.isArray(file.votes) &&
      file.votes.length === file.book.length &&
      Array.isArray(file.steps) &&
      range(file.steps.length, 1, 8),
    "HISTORY",
  )
  const round = await prepare(file.book, progress, file)
  for (const index of file.votes) await round.vote(index)
  for (const mode of file.steps) await round.execute(mode)
  check(eq(round.report(), file), "REPORT")
  return round
}
