import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import ganache from "ganache";
import {
  AbiCoder, BrowserProvider, ContractFactory, Wallet, TypedDataEncoder,
  keccak256, toUtf8Bytes,
} from "ethers";

const root = path.resolve(import.meta.dirname, "..");
const artifact = (name) => JSON.parse(fs.readFileSync(path.join(root, "artifacts", `${name}.json`), "utf8"));
const coder = AbiCoder.defaultAbiCoder();
const hashText = (text) => keccak256(toUtf8Bytes(text));
const rootOf = (leaves) => keccak256(coder.encode(["bytes32[]"], [leaves]));
const schemas = {
  IntentV2: [
    ["intentId", "bytes32"], ["owner", "address"], ["pairId", "bytes32"], ["baseToken", "address"], ["quoteToken", "address"],
    ["side", "uint8"], ["quantityBaseAtoms", "uint256"], ["limitPriceQuoteAtomsPerBaseAtom", "uint256"],
    ["maxPayAtoms", "uint256"], ["minReceiveAtoms", "uint256"], ["nonce", "uint256"], ["deadline", "uint256"], ["policyHash", "bytes32"],
  ],
  FillV2: [["batchId", "bytes32"], ["fillIndex", "uint256"], ["buyIntentId", "bytes32"], ["sellIntentId", "bytes32"], ["quantityBaseAtoms", "uint256"], ["priceQuoteAtomsPerBaseAtom", "uint256"], ["quoteAmountAtoms", "uint256"]],
  BatchV2: [["batchId", "bytes32"], ["pairId", "bytes32"], ["baseToken", "address"], ["quoteToken", "address"], ["clearingPriceQuoteAtomsPerBaseAtom", "uint256"], ["totalBaseAtoms", "uint256"], ["fillsHash", "bytes32"], ["intentRoot", "bytes32"], ["proofEvidenceRoot", "bytes32"], ["intentCheckRoot", "bytes32"], ["deadline", "uint256"], ["matcherVersion", "bytes32"]],
  UserAllocationApprovalV2: [["batchHash", "bytes32"], ["owner", "address"], ["allocationDigest", "bytes32"], ["side", "uint8"], ["baseDebitAtoms", "uint256"], ["baseCreditAtoms", "uint256"], ["quoteDebitAtoms", "uint256"], ["quoteCreditAtoms", "uint256"], ["maxPayAtoms", "uint256"], ["minReceiveAtoms", "uint256"], ["nonce", "uint256"], ["deadline", "uint256"]],
  BatchPermitV2: [["batchHash", "bytes32"], ["proofEvidenceRoot", "bytes32"], ["intentCheckRoot", "bytes32"], ["policyHash", "bytes32"], ["verifierEpoch", "uint256"], ["permitNonce", "uint256"], ["issuedAt", "uint256"], ["deadline", "uint256"]],
};
const typed = Object.fromEntries(Object.entries(schemas).map(([name, fields]) => [name, fields.map(([field, type]) => ({ name: field, type }))]));
const LEAF_TYPES = {
  proof: "ProofEvidenceV2(bytes32 intentId,bytes32 proofDigest,bytes32 manifestDigest,bytes32 circuitVersionHash,bytes32 modelVersionHash,bytes32 publicInstancesDigest,uint8 signal,bytes32 verifierBuildHash,bytes32 verificationRecordDigest,uint64 verifiedAt,uint64 expiresAt)",
  check: "IntentCheckV2(bytes32 intentId,bytes32 intentDigest,bytes32 proofEvidenceDigest,address recoveredSigner,uint8 signal,uint8 side,uint256 quantityBaseAtoms,uint256 limitPriceQuoteAtomsPerBaseAtom,uint256 nonce,uint64 intentDeadline,bytes32 policyHash,bytes32 policyVersionHash,uint8 outcome)",
  fill: "FillV2(bytes32 batchId,uint256 fillIndex,bytes32 buyIntentId,bytes32 sellIntentId,uint256 quantityBaseAtoms,uint256 priceQuoteAtomsPerBaseAtom,uint256 quoteAmountAtoms)",
};
const leaf = (type, fields, values) => keccak256(coder.encode(["bytes32", ...fields], [hashText(type), ...values]));

async function fixture({ baseKind = "MockBTC", quoteKind = "MockUSDC", clearingPrice = 645n,
  limits = [660n, 650n, 640n], maxPays = [400_000_000_000n, 270_000_000_000n, 800_000_000n],
  minReceives = [450_000_000n, 300_000_000n, 500_000_000_000n], batchTotalBase = 800_000_000n,
  batchTtl = 1800n } = {}) {
  const rpc = ganache.provider({ logging: { quiet: true }, wallet: { seed: "CipherMesh private settlement fixed local accounts" }, chain: { chainId: 31337, time: new Date("2026-01-01T00:00:00Z") } });
  const provider = new BrowserProvider(rpc);
  const signers = await Promise.all([0, 1, 2, 3, 4, 5].map((i) => provider.getSigner(i)));
  const keys = rpc.getInitialAccounts();
  const wallets = await Promise.all(signers.map(async (s) => new Wallet(keys[(await s.getAddress()).toLowerCase()].secretKey)));
  const [admin, buyerA, buyerB, seller, service, relayer] = signers;
  const [adminKey, buyerAKey, buyerBKey, sellerKey, serviceKey] = wallets;
  const base = await new ContractFactory(artifact(baseKind).abi, artifact(baseKind).bytecode, admin).deploy(await seller.getAddress(), 10n ** 12n);
  await base.waitForDeployment();
  const quote = await new ContractFactory(artifact(quoteKind).abi, artifact(quoteKind).bytecode, admin).deploy(await admin.getAddress(), 10n ** 18n);
  await quote.waitForDeployment();
  const addr = await admin.getAddress();
  const baseAddr = await base.getAddress();
  const quoteAddr = await quote.getAddress();
  const settlement = await new ContractFactory(artifact("CipherMeshBatchSettlementV2").abi, artifact("CipherMeshBatchSettlementV2").bytecode, admin)
    .deploy(addr, baseAddr, quoteAddr, await service.getAddress());
  await settlement.waitForDeployment();
  const SETTLEMENT = await settlement.getAddress();
  await (await quote.transfer(await buyerA.getAddress(), 10n ** 15n)).wait();
  await (await quote.transfer(await buyerB.getAddress(), 10n ** 15n)).wait();
  const now = BigInt((await provider.getBlock("latest")).timestamp);
  const batchDeadline = now + batchTtl;
  const domain = { name: "CipherMeshPrivateSettlement", version: "2", chainId: 31337, verifyingContract: SETTLEMENT };
  const pairId = await settlement.pairId();
  const owners = [await buyerA.getAddress(), await buyerB.getAddress(), await seller.getAddress()];
  const auth = [buyerAKey, buyerBKey, sellerKey];
  const params = [
    { side: 0, quantityBaseAtoms: 600_000_000n, limitPriceQuoteAtomsPerBaseAtom: limits[0], maxPayAtoms: maxPays[0], minReceiveAtoms: minReceives[0] },
    { side: 0, quantityBaseAtoms: 400_000_000n, limitPriceQuoteAtomsPerBaseAtom: limits[1], maxPayAtoms: maxPays[1], minReceiveAtoms: minReceives[1] },
    { side: 1, quantityBaseAtoms: 800_000_000n, limitPriceQuoteAtomsPerBaseAtom: limits[2], maxPayAtoms: maxPays[2], minReceiveAtoms: minReceives[2] },
  ];
  const specs = owners.map((owner, i) => ({ owner, key: auth[i], ...params[i], nonce: 11n + BigInt(i) }));
  for (const s of specs) {
    s.intentId = keccak256(coder.encode(["bytes32", "address", "bytes32", "uint256"], [hashText("IntentIdV2(address owner,bytes32 pairId,uint256 nonce)"), s.owner, pairId, s.nonce]));
  }
  specs.sort((a, b) => a.intentId.toLowerCase().localeCompare(b.intentId.toLowerCase()));
  const batchId = hashText("private-settlement-phase2c-local-success-batch");
  const intentRows = specs.map((s) => ({
    intentId: s.intentId, owner: s.owner, pairId, baseToken: baseAddr, quoteToken: quoteAddr, side: s.side,
    quantityBaseAtoms: s.quantityBaseAtoms, limitPriceQuoteAtomsPerBaseAtom: s.limitPriceQuoteAtomsPerBaseAtom,
    maxPayAtoms: s.maxPayAtoms, minReceiveAtoms: s.minReceiveAtoms, nonce: s.nonce,
    deadline: batchDeadline + 60n, policyHash: hashText("policy:buy-signal"),
  }));
  const intentSignatures = await Promise.all(intentRows.map((row, i) => specs[i].key.signTypedData(domain, { IntentV2: typed.IntentV2 }, row)));
  const intentDigests = intentRows.map((row) => TypedDataEncoder.hash(domain, { IntentV2: typed.IntentV2 }, row));
  const evidence = intentRows.map((row, i) => ({
    intentId: row.intentId, proofDigest: hashText(`proof-${i}`), manifestDigest: hashText("manifest-v1"), circuitVersionHash: hashText("circuit-v1"),
    modelVersionHash: hashText("model-v1"), publicInstancesDigest: hashText(`instances-${i}`), signal: row.side === 0 ? 1 : 2,
    verifierBuildHash: hashText("worker-v1"), verificationRecordDigest: hashText(`record-${i}`), verifiedAt: now, expiresAt: batchDeadline + 100n,
  }));
  const evidenceLeaves = evidence.map((e) => leaf(LEAF_TYPES.proof,
    ["bytes32", "bytes32", "bytes32", "bytes32", "bytes32", "bytes32", "uint8", "bytes32", "bytes32", "uint64", "uint64"],
    [e.intentId, e.proofDigest, e.manifestDigest, e.circuitVersionHash, e.modelVersionHash, e.publicInstancesDigest, e.signal, e.verifierBuildHash, e.verificationRecordDigest, e.verifiedAt, e.expiresAt]));
  const checks = intentRows.map((row, i) => ({
    intentId: row.intentId, intentDigest: intentDigests[i], proofEvidenceDigest: evidenceLeaves[i], recoveredSigner: row.owner,
    signal: evidence[i].signal, side: row.side, quantityBaseAtoms: row.quantityBaseAtoms,
    limitPriceQuoteAtomsPerBaseAtom: row.limitPriceQuoteAtomsPerBaseAtom, nonce: row.nonce,
    intentDeadline: row.deadline, policyHash: row.policyHash, policyVersionHash: hashText("signal-policy-v1"), outcome: 1,
  }));
  const checkLeaves = checks.map((c) => leaf(LEAF_TYPES.check,
    ["bytes32", "bytes32", "bytes32", "address", "uint8", "uint8", "uint256", "uint256", "uint256", "uint64", "bytes32", "bytes32", "uint8"],
    [c.intentId, c.intentDigest, c.proofEvidenceDigest, c.recoveredSigner, c.signal, c.side, c.quantityBaseAtoms, c.limitPriceQuoteAtomsPerBaseAtom, c.nonce, c.intentDeadline, c.policyHash, c.policyVersionHash, c.outcome]));

  const buyers = specs.filter((s) => s.side === 0).sort((a, b) => a.intentId.toLowerCase().localeCompare(b.intentId.toLowerCase()));
  const sellerSpec = specs.find((s) => s.side === 1);
  const fillSpecs = buyers.map((buyer) => ({ buy: buyer, sell: sellerSpec, quantity: buyer.quantityBaseAtoms * 800_000_000n / 1_000_000_000n }));
  const fills = fillSpecs.map((f, i) => ({ batchId, fillIndex: BigInt(i), buyIntentId: f.buy.intentId, sellIntentId: f.sell.intentId, quantityBaseAtoms: f.quantity, priceQuoteAtomsPerBaseAtom: clearingPrice, quoteAmountAtoms: f.quantity * clearingPrice }));
  const fillLeaves = fills.map((f) => leaf(LEAF_TYPES.fill,
    ["bytes32", "uint256", "bytes32", "bytes32", "uint256", "uint256", "uint256"],
    [f.batchId, f.fillIndex, f.buyIntentId, f.sellIntentId, f.quantityBaseAtoms, f.priceQuoteAtomsPerBaseAtom, f.quoteAmountAtoms]));
  const batch = {
    batchId, pairId, baseToken: baseAddr, quoteToken: quoteAddr, clearingPriceQuoteAtomsPerBaseAtom: clearingPrice,
    totalBaseAtoms: batchTotalBase, fillsHash: rootOf(fillLeaves), intentRoot: rootOf(intentDigests),
    proofEvidenceRoot: rootOf(evidenceLeaves), intentCheckRoot: rootOf(checkLeaves), deadline: batchDeadline,
    matcherVersion: hashText("CIPHERMESH_PRIVATE_SETTLEMENT_INTEGER_UNIFORM_V1"),
  };
  const batchHash = TypedDataEncoder.hash(domain, { BatchV2: typed.BatchV2 }, batch);
  const allocations = specs.map((s, i) => {
    const related = fills.filter((f) => f.buyIntentId === s.intentId || f.sellIntentId === s.intentId);
    const baseDebitAtoms = s.side === 1 ? related.reduce((n, f) => n + f.quantityBaseAtoms, 0n) : 0n;
    const baseCreditAtoms = s.side === 0 ? related.reduce((n, f) => n + f.quantityBaseAtoms, 0n) : 0n;
    const quoteDebitAtoms = s.side === 0 ? related.reduce((n, f) => n + f.quoteAmountAtoms, 0n) : 0n;
    const quoteCreditAtoms = s.side === 1 ? related.reduce((n, f) => n + f.quoteAmountAtoms, 0n) : 0n;
    const allocationDigest = rootOf(related.map((f) => fillLeaves[fills.indexOf(f)]));
    return { batchHash, owner: s.owner, allocationDigest, side: s.side, baseDebitAtoms, baseCreditAtoms, quoteDebitAtoms, quoteCreditAtoms,
      maxPayAtoms: s.maxPayAtoms, minReceiveAtoms: s.minReceiveAtoms, nonce: 71n + BigInt(i), deadline: batchDeadline + 120n };
  });
  const allocationSignatures = await Promise.all(allocations.map((a, i) => specs[i].key.signTypedData(domain, { UserAllocationApprovalV2: typed.UserAllocationApprovalV2 }, a)));
  const permit = { batchHash, proofEvidenceRoot: batch.proofEvidenceRoot, intentCheckRoot: batch.intentCheckRoot, policyHash: hashText("policy:buy-signal"),
    verifierEpoch: await settlement.verifierEpoch(), permitNonce: 901n, issuedAt: now, deadline: batchDeadline + 120n };
  const serviceSignature = await serviceKey.signTypedData(domain, { BatchPermitV2: typed.BatchPermitV2 }, permit);
  const args = [batch, intentRows, intentSignatures, evidence, checks, fills, allocations, allocationSignatures, permit, serviceSignature];
  return { rpc, provider, signers, wallets, admin, buyerA, buyerB, seller, service, relayer, base, quote, settlement, domain, specs, args, batch, fills, allocations, batchHash };
}

async function approveAndSettle(ctx, { overapprove = false } = {}) {
  const { buyerA, buyerB, seller, base, quote, settlement } = ctx;
  const approvals = [
    base.connect(seller).approve(await settlement.getAddress(), overapprove ? 1_000_000_000n : 800_000_000n),
    quote.connect(buyerA).approve(await settlement.getAddress(), overapprove ? 500_000_000_000n : 309_600_000_000n),
    quote.connect(buyerB).approve(await settlement.getAddress(), overapprove ? 500_000_000_000n : 206_400_000_000n),
  ];
  await Promise.all((await Promise.all(approvals)).map((tx) => tx.wait()));
  return settlement.connect(ctx.relayer).settleBatch(...ctx.args);
}

async function settlementFailure(ctx, match) {
  const before = await snapshot(ctx);
  await assert.rejects(match());
  assert.deepEqual(await snapshot(ctx), before);
}

async function snapshot(ctx) {
  const owners = [ctx.buyerA, ctx.buyerB, ctx.seller];
  const addresses = await Promise.all(owners.map((s) => s.getAddress()));
  return {
    base: await Promise.all(addresses.map((a) => ctx.base.balanceOf(a))),
    quote: await Promise.all(addresses.map((a) => ctx.quote.balanceOf(a))),
    baseAllowances: await Promise.all(addresses.map((a) => ctx.base.allowance(a, ctx.settlement.target))),
    quoteAllowances: await Promise.all(addresses.map((a) => ctx.quote.allowance(a, ctx.settlement.target))),
    status: await ctx.settlement.batchStatus(ctx.batch.batchId),
    intentNonces: await Promise.all(ctx.args[1].map((i) => ctx.settlement.usedIntentNonce(i.owner, i.nonce))),
    allocationNonces: await Promise.all(ctx.args[6].map((a) => ctx.settlement.usedAllocationNonce(a.owner, a.nonce))),
    permitNonce: await ctx.settlement.usedPermitNonce(await ctx.service.getAddress(), ctx.args[8].permitNonce),
  };
}

test("three-user two-fill partial batch settles atomically and emits reconstructable events", async () => {
  const ctx = await fixture();
  for (const intent of ctx.args[1]) assert.equal(await ctx.settlement.hashIntent(intent), TypedDataEncoder.hash(ctx.domain, { IntentV2: typed.IntentV2 }, intent));
  assert.equal(await ctx.settlement.hashBatch(ctx.batch), ctx.batchHash);
  for (const approval of ctx.args[6]) assert.equal(await ctx.settlement.hashAllocation(approval), TypedDataEncoder.hash(ctx.domain, { UserAllocationApprovalV2: typed.UserAllocationApprovalV2 }, approval));
  assert.equal(await ctx.settlement.hashPermit(ctx.args[8]), TypedDataEncoder.hash(ctx.domain, { BatchPermitV2: typed.BatchPermitV2 }, ctx.args[8]));
  for (const fill of ctx.fills) assert.equal(await ctx.settlement.hashFill(fill), leaf(LEAF_TYPES.fill,
    ["bytes32", "uint256", "bytes32", "bytes32", "uint256", "uint256", "uint256"],
    [fill.batchId, fill.fillIndex, fill.buyIntentId, fill.sellIntentId, fill.quantityBaseAtoms, fill.priceQuoteAtomsPerBaseAtom, fill.quoteAmountAtoms]));
  const btcBefore = await Promise.all([ctx.buyerA, ctx.buyerB, ctx.seller].map(async (s) => ctx.base.balanceOf(await s.getAddress())));
  const usdBefore = await Promise.all([ctx.buyerA, ctx.buyerB, ctx.seller].map(async (s) => ctx.quote.balanceOf(await s.getAddress())));
  let tx;
  tx = await approveAndSettle(ctx, { overapprove: true });
  const receipt = await tx.wait();
  const btcAfter = await Promise.all([ctx.buyerA, ctx.buyerB, ctx.seller].map(async (s) => ctx.base.balanceOf(await s.getAddress())));
  const usdAfter = await Promise.all([ctx.buyerA, ctx.buyerB, ctx.seller].map(async (s) => ctx.quote.balanceOf(await s.getAddress())));
  assert.deepEqual(btcAfter.map(String), [String(btcBefore[0] + 480_000_000n), String(btcBefore[1] + 320_000_000n), String(btcBefore[2] - 800_000_000n)]);
  assert.deepEqual(usdAfter.map(String), [String(usdBefore[0] - 309_600_000_000n), String(usdBefore[1] - 206_400_000_000n), String(usdBefore[2] + 516_000_000_000n)]);
  assert.equal(await ctx.quote.allowance(await ctx.buyerA.getAddress(), await ctx.settlement.getAddress()), 190_400_000_000n);
  assert.equal(await ctx.quote.allowance(await ctx.buyerB.getAddress(), await ctx.settlement.getAddress()), 293_600_000_000n);
  assert.equal(await ctx.base.allowance(await ctx.seller.getAddress(), await ctx.settlement.getAddress()), 200_000_000n);
  assert.equal(await ctx.settlement.batchStatus(ctx.batch.batchId), 1n);
  assert.equal(await ctx.settlement.usedIntentNonce(ctx.specs[0].owner, ctx.specs[0].nonce), true);
  assert.equal(await ctx.settlement.usedAllocationNonce(ctx.args[6][0].owner, ctx.args[6][0].nonce), true);
  assert.equal(await ctx.base.balanceOf(await ctx.settlement.getAddress()), 0n);
  assert.equal(await ctx.quote.balanceOf(await ctx.settlement.getAddress()), 0n);
  const parsed = receipt.logs.map((log) => { try { return ctx.settlement.interface.parseLog(log); } catch { return null; } }).filter(Boolean);
  const settled = parsed.find((event) => event.name === "BatchSettled");
  assert.equal(settled.args.batchId, ctx.batch.batchId);
  assert.equal(settled.args.totalBaseAtoms, 800_000_000n);
  assert.equal(settled.args.totalQuoteAtoms, 516_000_000_000n);
  const fills = parsed.filter((event) => event.name === "FillSettled");
  assert.equal(fills.length, 2);
  assert.deepEqual(fills.map((event) => event.args.quantityBaseAtoms).sort((a, b) => Number(a - b)), [320_000_000n, 480_000_000n]);
  console.log(`PRIVATE_SETTLEMENT_V2_SUCCESS_GAS=${receipt.gasUsed}`);
  await ctx.rpc.disconnect();
});

test("two-hour local acceptance batch settles with three exact allowances and no custody residue", async () => {
  const ctx = await fixture({ batchTtl: 7200n });
  assert.equal(await ctx.settlement.MAX_BATCH_TTL(), 7200n);
  const before = await snapshot(ctx);
  const tx = await approveAndSettle(ctx);
  const receipt = await tx.wait();
  assert.equal(receipt.status, 1);
  const after = await snapshot(ctx);
  assert.deepEqual(after.baseAllowances.map(String), ["0", "0", "0"]);
  assert.deepEqual(after.quoteAllowances.map(String), ["0", "0", "0"]);
  assert.equal(await ctx.base.balanceOf(await ctx.settlement.getAddress()), 0n);
  assert.equal(await ctx.quote.balanceOf(await ctx.settlement.getAddress()), 0n);
  assert.equal(after.base.reduce((sum, value) => sum + value, 0n), before.base.reduce((sum, value) => sum + value, 0n));
  assert.equal(after.quote.reduce((sum, value) => sum + value, 0n), before.quote.reduce((sum, value) => sum + value, 0n));
  const parsed = receipt.logs.map((log) => { try { return ctx.settlement.interface.parseLog(log); } catch { return null; } }).filter(Boolean);
  assert.equal(parsed.filter((event) => event.name === "BatchSettled").length, 1);
  assert.equal(parsed.filter((event) => event.name === "FillSettled").length, 2);
  assert.equal(ctx.args[6].length, 3);
  console.log(`PRIVATE_SETTLEMENT_V2_LOCAL_2H_SMOKE_GAS=${receipt.gasUsed}`);
  await ctx.rpc.disconnect();
});

test("mutated signatures, domains, tokens, allocations, evidence roots and fills are rejected", async () => {
  const ctx = await fixture();
  await (await ctx.base.connect(ctx.seller).approve(await ctx.settlement.getAddress(), 1_000_000_000n)).wait();
  await (await ctx.quote.connect(ctx.buyerA).approve(await ctx.settlement.getAddress(), 1_000_000_000_000n)).wait();
  await (await ctx.quote.connect(ctx.buyerB).approve(await ctx.settlement.getAddress(), 1_000_000_000_000n)).wait();
  const cases = [
    (a) => { a[2][0] = `0x${"00".repeat(65)}`; },
    (a) => { a[7][0] = `0x${"00".repeat(65)}`; },
    (a) => { a[9] = `0x${"00".repeat(65)}`; },
    (a) => { a[0] = { ...a[0], batchId: hashText("other-batch") }; },
    (a) => { a[0] = { ...a[0], baseToken: "0x000000000000000000000000000000000000dEaD" }; },
    (a) => { a[0] = { ...a[0], intentCheckRoot: hashText("other-check-root") }; },
    (a) => { a[0] = { ...a[0], proofEvidenceRoot: hashText("other-proof-root") }; },
    (a) => { a[5][0] = { ...a[5][0], quoteAmountAtoms: a[5][0].quoteAmountAtoms + 1n }; },
    (a) => { a[1][0] = { ...a[1][0], owner: "0x000000000000000000000000000000000000dEaD" }; },
  ];
  for (const mutate of cases) {
    const copy = structuredClone(ctx.args);
    mutate(copy);
    await assert.rejects(ctx.settlement.settleBatch(...copy));
  }
  const wrongDomainCtx = await fixture();
  const copied = structuredClone(wrongDomainCtx.args);
  copied[2][0] = await wrongDomainCtx.wallets[0].signTypedData({ ...wrongDomainCtx.domain, chainId: 1 }, { IntentV2: typed.IntentV2 }, copied[1][0]);
  await assert.rejects(wrongDomainCtx.settlement.settleBatch(...copied));
  const wrongContract = structuredClone(wrongDomainCtx.args);
  wrongContract[2][0] = await wrongDomainCtx.wallets[0].signTypedData({ ...wrongDomainCtx.domain, verifyingContract: "0x0000000000000000000000000000000000000001" }, { IntentV2: typed.IntentV2 }, wrongContract[1][0]);
  await assert.rejects(wrongDomainCtx.settlement.settleBatch(...wrongContract));
  await ctx.rpc.disconnect();
  await wrongDomainCtx.rpc.disconnect();
});

test("business limits, payment caps, minimum receipts, conservation and deadlines are enforced", async () => {
  const cases = [
    await fixture({ clearingPrice: 700n }),
    await fixture({ maxPays: [300_000_000_000n, 270_000_000_000n, 800_000_000n] }),
    await fixture({ minReceives: [490_000_000n, 300_000_000n, 500_000_000_000n] }),
    await fixture({ batchTotalBase: 800_000_001n }),
  ];
  for (const ctx of cases) {
    await (await ctx.base.connect(ctx.seller).approve(await ctx.settlement.getAddress(), 1_000_000_000n)).wait();
    await (await ctx.quote.connect(ctx.buyerA).approve(await ctx.settlement.getAddress(), 1_000_000_000_000n)).wait();
    await (await ctx.quote.connect(ctx.buyerB).approve(await ctx.settlement.getAddress(), 1_000_000_000_000n)).wait();
    await assert.rejects(ctx.settlement.settleBatch(...ctx.args));
    await ctx.rpc.disconnect();
  }
});

test("cancelled intent and allocation nonces cannot settle; settled batch is not replayable", async () => {
  const ctx = await fixture();
  await (await ctx.base.connect(ctx.seller).approve(await ctx.settlement.getAddress(), 1_000_000_000n)).wait();
  await (await ctx.quote.connect(ctx.buyerA).approve(await ctx.settlement.getAddress(), 1_000_000_000_000n)).wait();
  await (await ctx.quote.connect(ctx.buyerB).approve(await ctx.settlement.getAddress(), 1_000_000_000_000n)).wait();
  const buyerAddress = await ctx.buyerA.getAddress();
  const buyerIntent = ctx.args[1].find((i) => i.owner.toLowerCase() === buyerAddress.toLowerCase());
  await (await ctx.settlement.connect(ctx.buyerA).cancelIntentNonce(buyerIntent.nonce)).wait();
  await assert.rejects(ctx.settlement.settleBatch(...ctx.args));
  const allocationCancelled = await fixture();
  await (await allocationCancelled.base.connect(allocationCancelled.seller).approve(await allocationCancelled.settlement.getAddress(), 1_000_000_000n)).wait();
  await (await allocationCancelled.quote.connect(allocationCancelled.buyerA).approve(await allocationCancelled.settlement.getAddress(), 1_000_000_000_000n)).wait();
  await (await allocationCancelled.quote.connect(allocationCancelled.buyerB).approve(await allocationCancelled.settlement.getAddress(), 1_000_000_000_000n)).wait();
  const allocBuyerAddress = await allocationCancelled.buyerA.getAddress();
  const allocA = allocationCancelled.args[6].find((a) => a.owner.toLowerCase() === allocBuyerAddress.toLowerCase());
  await (await allocationCancelled.settlement.connect(allocationCancelled.buyerA).cancelAllocationNonce(allocA.nonce)).wait();
  await assert.rejects(allocationCancelled.settlement.settleBatch(...allocationCancelled.args));
  const fresh = await fixture();
  await (await fresh.base.connect(fresh.seller).approve(await fresh.settlement.getAddress(), 1_000_000_000n)).wait();
  await (await fresh.quote.connect(fresh.buyerA).approve(await fresh.settlement.getAddress(), 1_000_000_000_000n)).wait();
  await (await fresh.quote.connect(fresh.buyerB).approve(await fresh.settlement.getAddress(), 1_000_000_000_000n)).wait();
  await (await fresh.settlement.connect(fresh.relayer).settleBatch(...fresh.args)).wait();
  for (const intent of fresh.args[1]) assert.equal(await fresh.settlement.usedIntentNonce(intent.owner, intent.nonce), true);
  for (const allocation of fresh.args[6]) assert.equal(await fresh.settlement.usedAllocationNonce(allocation.owner, allocation.nonce), true);
  assert.equal(await fresh.settlement.usedPermitNonce(await fresh.service.getAddress(), fresh.args[8].permitNonce), true);
  await assert.rejects(fresh.settlement.connect(fresh.relayer).settleBatch(...fresh.args));
  await ctx.rpc.disconnect();
  await allocationCancelled.rpc.disconnect();
  await fresh.rpc.disconnect();
});

test("insufficient allowance and a later transferFrom failure roll back all balances and replay state", async () => {
  const ctx = await fixture();
  await (await ctx.base.connect(ctx.seller).approve(await ctx.settlement.getAddress(), 1_000_000_000n)).wait();
  await (await ctx.quote.connect(ctx.buyerA).approve(await ctx.settlement.getAddress(), 309_600_000_000n)).wait();
  await (await ctx.quote.connect(ctx.buyerB).approve(await ctx.settlement.getAddress(), 1n)).wait();
  await settlementFailure(ctx, () => ctx.settlement.settleBatch(...ctx.args));
  await ctx.rpc.disconnect();

  const failing = await fixture({ baseKind: "PrivateSettlementFailingTestToken" });
  await (await failing.base.connect(failing.seller).approve(await failing.settlement.getAddress(), 1_000_000_000n)).wait();
  await (await failing.quote.connect(failing.buyerA).approve(await failing.settlement.getAddress(), 1_000_000_000_000n)).wait();
  await (await failing.quote.connect(failing.buyerB).approve(await failing.settlement.getAddress(), 1_000_000_000_000n)).wait();
  await (await failing.base.setFailTransferFrom(true)).wait();
  await settlementFailure(failing, () => failing.settlement.settleBatch(...failing.args));
  await failing.rpc.disconnect();

  const balanceShort = await fixture();
  await (await balanceShort.base.connect(balanceShort.seller).approve(await balanceShort.settlement.getAddress(), 1_000_000_000n)).wait();
  await (await balanceShort.quote.connect(balanceShort.buyerA).approve(await balanceShort.settlement.getAddress(), 1_000_000_000_000n)).wait();
  await (await balanceShort.quote.connect(balanceShort.buyerB).approve(await balanceShort.settlement.getAddress(), 1_000_000_000_000n)).wait();
  await (await balanceShort.quote.connect(balanceShort.buyerA).transfer(await balanceShort.admin.getAddress(), 10n ** 15n)).wait();
  await settlementFailure(balanceShort, () => balanceShort.settlement.settleBatch(...balanceShort.args));
  await balanceShort.rpc.disconnect();
});

test("reentrant token callback cannot enter settlement; verifier rotation invalidates old permits", async () => {
  const ctx = await fixture({ baseKind: "PrivateSettlementReentrantTestToken" });
  await (await ctx.base.connect(ctx.seller).approve(await ctx.settlement.getAddress(), 1_000_000_000n)).wait();
  await (await ctx.quote.connect(ctx.buyerA).approve(await ctx.settlement.getAddress(), 1_000_000_000_000n)).wait();
  await (await ctx.quote.connect(ctx.buyerB).approve(await ctx.settlement.getAddress(), 1_000_000_000_000n)).wait();
  const callback = ctx.settlement.interface.encodeFunctionData("settleBatch", ctx.args);
  await (await ctx.base.configureCallback(await ctx.settlement.getAddress(), callback)).wait();
  await (await ctx.settlement.setVerifierSigner(await ctx.admin.getAddress())).wait();
  await assert.rejects(ctx.settlement.settleBatch(...ctx.args));
  assert.equal(await ctx.base.callbackAttempted(), false); // old permit rejected before token interaction
  await (await ctx.settlement.setVerifierSigner(await ctx.service.getAddress())).wait();
  const fresh = await fixture({ baseKind: "PrivateSettlementReentrantTestToken" });
  await (await fresh.base.connect(fresh.seller).approve(await fresh.settlement.getAddress(), 1_000_000_000n)).wait();
  await (await fresh.quote.connect(fresh.buyerA).approve(await fresh.settlement.getAddress(), 1_000_000_000_000n)).wait();
  await (await fresh.quote.connect(fresh.buyerB).approve(await fresh.settlement.getAddress(), 1_000_000_000_000n)).wait();
  await (await fresh.base.configureCallback(await fresh.settlement.getAddress(), ctx.settlement.interface.encodeFunctionData("settleBatch", fresh.args))).wait();
  await (await fresh.settlement.connect(fresh.relayer).settleBatch(...fresh.args)).wait();
  assert.equal(await fresh.base.callbackAttempted(), true);
  assert.equal(await fresh.base.callbackSucceeded(), false);
  await fresh.rpc.disconnect();
  await ctx.rpc.disconnect();
});
