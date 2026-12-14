// Read-only verifier. It has no VM, proving key, wallets, chain client or order book.
// The verification key and the four EIP-712 schemas are pinned at build time.
import {
  AbiCoder,
  getAddress,
  id,
  keccak256,
  recoverAddress,
  Signature,
  toBeHex,
  TypedDataEncoder,
} from "ethers"
import { bn254 } from "@noble/curves/bn254.js"
import spec from "./build/desk-spec.json" with { type: "json" }
import vk from "./build/vk.json" with { type: "json" }

const { schema, keyId } = spec
const abi = AbiCoder.defaultAbiCoder()
const hash = (types, values) => keccak256(abi.encode(types, values))
const root = (leaves) => hash(["bytes32[]"], [leaves])
const exact = (obj, keys) =>
  !!obj &&
  typeof obj === "object" &&
  !Array.isArray(obj) &&
  Object.keys(obj).length === keys.length &&
  keys.every((k) => Object.hasOwn(obj, k))
const word = (x) => typeof x === "string" && /^0x[0-9a-f]{64}$/.test(x)
const address = (x) =>
  typeof x === "string" && /^0x[0-9a-fA-F]{40}$/.test(x) && getAddress(x) === x && BigInt(x) !== 0n
const uint = (x) => Number.isSafeInteger(x) && x >= 0
function shape(obj, name) {
  const fields = schema[name]
  return (
    exact(
      obj,
      fields.map((f) => f.name),
    ) &&
    fields.every(({ name: key, type }) =>
      (type === "bytes32" ? word : type === "address" ? address : uint)(obj[key]),
    )
  )
}
function signed(digest, signature, expected) {
  return (
    typeof signature === "string" &&
    /^0x[0-9a-f]{130}$/.test(signature) &&
    Signature.from(signature).serialized === signature &&
    recoverAddress(digest, signature) === expected
  )
}
const labels = ["FORMAT", "INTENT", "APPROVAL", "AMOUNT", "GROTH16", "BINDING"]
export const deskSteps = Object.freeze(labels)

// Same statement as Budget.circom. Decode the Solidity G2 ordering back
// into Fp2 c0,c1 and check the Groth16 pairing product independently.
export function verifyBudget(proof, amount, owner) {
  const {
    G1,
    G2,
    fields: { Fp, Fr, Fp12 },
  } = bn254
  const digits = (x) => typeof x === "string" && /^(0|[1-9][0-9]{0,76})$/.test(x)
  if (
    !Array.isArray(proof) ||
    proof.length !== 9 ||
    !proof.every(digits) ||
    !uint(amount) ||
    !address(owner) ||
    BigInt(proof[0]) >= Fr.ORDER ||
    proof.slice(1).some((s) => BigInt(s) >= Fp.ORDER)
  )
    return false
  const g1 = ([x, y]) => G1.Point.fromAffine({ x: BigInt(x), y: BigInt(y) })
  const fp2 = ([a, b]) => ({ c0: BigInt(a), c1: BigInt(b) })
  const g2 = ([x, y]) => G2.Point.fromAffine({ x: fp2(x), y: fp2(y) })
  const [commitment, ax, ay, b0, b1, b2, b3, cx, cy] = proof
  const signals = [commitment, amount, owner].map(BigInt)
  let acc = g1(vk.IC[0])
  signals.forEach((x, i) => {
    if (x !== 0n) acc = acc.add(g1(vk.IC[i + 1]).multiply(x))
  })
  const pairs = [
    {
      g1: g1([ax, ay]).negate(),
      g2: g2([
        [b1, b0],
        [b3, b2],
      ]),
    },
    { g1: acc, g2: g2(vk.vk_gamma_2) },
    { g1: g1([cx, cy]), g2: g2(vk.vk_delta_2) },
    { g1: g1(vk.vk_alpha_1), g2: g2(vk.vk_beta_2) },
  ]
  for (const p of pairs) {
    p.g1.assertValidity()
    p.g2.assertValidity()
  }
  return Fp12.eql(bn254.pairingBatch(pairs), Fp12.ONE)
}

export function verifyDesk(packet, progress = () => {}) {
  let stage = 0
  const check = (ok) => {
    if (!ok) throw Error()
  }
  const passed = () => progress(labels[stage++])
  try {
    check(
      exact(packet, [
        "version",
        "contract",
        "batch",
        "position",
        "siblings",
        "intent",
        "intentSignature",
        "allocation",
        "approvalSignature",
        "proof",
      ]),
    )
    const {
      contract,
      batch: b,
      position: i,
      siblings,
      intent: o,
      intentSignature,
      allocation: a,
      approvalSignature,
      proof,
    } = packet
    check(
      packet.version === "ciphermesh:desk:1" &&
        address(contract) &&
        shape(b, "BatchV2") &&
        shape(o, "IntentV2") &&
        shape(a, "UserAllocationApprovalV2") &&
        Array.isArray(siblings) &&
        siblings.length >= 2 &&
        siblings.length <= 7 &&
        uint(i) &&
        i <= siblings.length &&
        siblings.every((pair) => Array.isArray(pair) && pair.length === 2 && pair.every(word)) &&
        Array.isArray(proof) &&
        proof.length === 9 &&
        proof.every((x) => typeof x === "string" && /^(0|[1-9][0-9]{0,76})$/.test(x)),
    )
    const now = b.deadline - 3600
    const domain = {
      name: "CipherMeshPrivateSettlement",
      version: "2",
      chainId: 31337,
      verifyingContract: contract,
    }
    const digest = (name, obj) => TypedDataEncoder.hash(domain, { [name]: schema[name] }, obj)
    const batchHash = digest("BatchV2", b)
    const intentDigest = digest("IntentV2", o)
    const place = (column, leaf) => {
      const hashes = siblings.map((pair) => pair[column])
      hashes.splice(i, 0, leaf)
      check(new Set(hashes).size === hashes.length)
      return root(hashes)
    }
    check(
      now >= 1e9 &&
        now <= 1e10 &&
        b.matcherVersion === id("V2 integer pro-rata") &&
        b.baseToken !== b.quoteToken,
    )
    passed()
    const { owner, side } = o
    check(
      o.baseToken === b.baseToken &&
        o.quoteToken === b.quoteToken &&
        o.pairId === b.pairId &&
        o.pairId ===
          hash(
            ["bytes32", "uint256", "address", "address"],
            [id("CIPHERMESH_PRIVATE_SETTLEMENT_PAIR_V2"), 31337, b.baseToken, b.quoteToken],
          ) &&
        o.intentId ===
          hash(
            ["bytes32", "address", "bytes32", "uint256"],
            [id("IntentIdV2(address owner,bytes32 pairId,uint256 nonce)"), owner, b.pairId, 1],
          ) &&
        o.nonce === 1 &&
        o.deadline === b.deadline + 60 &&
        side <= 1 &&
        signed(intentDigest, intentSignature, owner) &&
        place(0, intentDigest) === b.intentRoot,
    )
    passed()
    check(
      a.batchHash === batchHash &&
        a.owner === owner &&
        a.side === side &&
        a.nonce === 2 &&
        a.deadline === o.deadline &&
        signed(digest("UserAllocationApprovalV2", a), approvalSignature, owner),
    )
    passed()
    const qty = o.quantityBaseAtoms,
      limit = o.limitPriceQuoteAtomsPerBaseAtom
    const price = b.clearingPriceQuoteAtomsPerBaseAtom
    const fill = side ? a.baseDebitAtoms : a.baseCreditAtoms
    const amount = side ? a.quoteCreditAtoms : a.quoteDebitAtoms
    check(
      price >= 1 &&
        price <= 5000 &&
        qty > 0 &&
        qty <= 100e8 &&
        limit > 0 &&
        limit <= 5000 &&
        b.totalBaseAtoms > 0 &&
        b.totalBaseAtoms <= 400e8 &&
        fill <= qty &&
        fill <= b.totalBaseAtoms &&
        amount === fill * price &&
        (fill === 0 || (side ? price >= limit : price <= limit)) &&
        (side
          ? a.baseCreditAtoms === 0 && a.quoteDebitAtoms === 0
          : a.baseDebitAtoms === 0 && a.quoteCreditAtoms === 0) &&
        a.maxPayAtoms === o.maxPayAtoms &&
        o.maxPayAtoms === (side ? qty : qty * limit) &&
        a.minReceiveAtoms === 0 &&
        o.minReceiveAtoms === 0,
    )
    passed()
    check(toBeHex(BigInt(proof[0]), 32) === o.policyHash && verifyBudget(proof, amount, owner))
    passed()
    const proofDigest = hash(["uint256[8]"], [proof.slice(1)])
    const evidence = {
      intentId: o.intentId,
      proofDigest,
      manifestDigest: id("ciphermesh:studio:1"),
      circuitVersionHash: keyId,
      modelVersionHash: id("No ML: notional ceiling"),
      publicInstancesDigest: hash(["uint256[3]"], [[proof[0], amount, owner]]),
      signal: side + 1,
      verifierBuildHash: keyId,
      verificationRecordDigest: id(keyId + proofDigest + intentDigest),
      verifiedAt: now,
      expiresAt: o.deadline,
    }
    const proofLeaf = TypedDataEncoder.hashStruct(
      "ProofEvidenceV2",
      { ProofEvidenceV2: schema.ProofEvidenceV2 },
      evidence,
    )
    check(place(1, proofLeaf) === b.proofEvidenceRoot)
    passed()
    return {
      owner,
      batchHash,
      intentDigest,
      proofDigest,
      side,
      qty,
      price,
      fill,
      amount,
      now,
      peers: siblings.length,
    }
  } catch {
    throw Error(labels[stage] || "FORMAT")
  }
}
