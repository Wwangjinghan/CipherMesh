import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import ganache from "ganache";
import { BrowserProvider, ContractFactory, Wallet, keccak256, toUtf8Bytes } from "ethers";

const root = path.resolve(import.meta.dirname, "..");
const artifact = (name) => JSON.parse(fs.readFileSync(path.join(root, "artifacts", `${name}.json`), "utf8"));
const types = {
  SettlementPlanV1: [
    { name: "settlementId", type: "bytes32" },
    { name: "coordinationDigest", type: "bytes32" },
    { name: "buyer", type: "address" },
    { name: "seller", type: "address" },
    { name: "baseToken", type: "address" },
    { name: "quoteToken", type: "address" },
    { name: "baseAmount", type: "uint256" },
    { name: "quoteAmount", type: "uint256" },
    { name: "residualBaseAmount", type: "uint256" },
    { name: "deadline", type: "uint256" },
    { name: "buyerNonce", type: "uint256" },
    { name: "sellerNonce", type: "uint256" },
    { name: "mechanismVersion", type: "bytes32" },
  ],
};

async function fixture({ quoteApproval = true } = {}) {
  const ganacheProvider = ganache.provider({ logging: { quiet: true }, chain: { chainId: 31337 } });
  const provider = new BrowserProvider(ganacheProvider);
  const [deployer, buyer, seller, unselected] = await Promise.all([0, 1, 2, 3].map((i) => provider.getSigner(i)));
  const accounts = ganacheProvider.getInitialAccounts();
  const authWallet = async (signer) => new Wallet(accounts[(await signer.getAddress()).toLowerCase()].secretKey);
  const [buyerAuth, sellerAuth, unselectedAuth] = await Promise.all(
    [buyer, seller, unselected].map(authWallet),
  );
  const BTC = new ContractFactory(artifact("MockBTC").abi, artifact("MockBTC").bytecode, deployer);
  const USDC = new ContractFactory(artifact("MockUSDC").abi, artifact("MockUSDC").bytecode, deployer);
  const Settlement = new ContractFactory(artifact("CipherMeshTestnetSettlementV1").abi, artifact("CipherMeshTestnetSettlementV1").bytecode, deployer);
  const btc = await BTC.deploy(await seller.getAddress(), 100n * 10n ** 8n);
  const usdc = await USDC.deploy(await buyer.getAddress(), 10_000_000n * 10n ** 6n);
  const settlement = await Settlement.deploy();
  await Promise.all([btc.waitForDeployment(), usdc.waitForDeployment(), settlement.waitForDeployment()]);
  const baseAmount = 80n * 10n ** 8n;
  const quoteAmount = 80n * 65_000n * 10n ** 6n;
  await (await btc.connect(seller).approve(await settlement.getAddress(), baseAmount)).wait();
  if (quoteApproval) await (await usdc.connect(buyer).approve(await settlement.getAddress(), quoteAmount)).wait();
  const block = await provider.getBlock("latest");
  const plan = {
    settlementId: keccak256(toUtf8Bytes("batch-100-80")),
    coordinationDigest: keccak256(toUtf8Bytes("authoritative-layer2-result")),
    buyer: await buyer.getAddress(), seller: await seller.getAddress(),
    baseToken: await btc.getAddress(), quoteToken: await usdc.getAddress(),
    baseAmount, quoteAmount, residualBaseAmount: 20n * 10n ** 8n,
    deadline: BigInt(block.timestamp + 900), buyerNonce: 17n, sellerNonce: 29n,
    mechanismVersion: keccak256(toUtf8Bytes("ciphermesh-netting-v1")),
  };
  const domain = { name: "CipherMeshTestnetSettlement", version: "1", chainId: 31337, verifyingContract: await settlement.getAddress() };
  return { provider, deployer, buyer, seller, unselected, buyerAuth, sellerAuth, unselectedAuth, btc, usdc, settlement, plan, domain };
}

async function signatures(ctx, plan = ctx.plan) {
  return [
    await ctx.buyerAuth.signTypedData(ctx.domain, types, plan),
    await ctx.sellerAuth.signTypedData(ctx.domain, types, plan),
  ];
}

test("settles internal 80 atomically, records residual 20, and rejects replay", async () => {
  const ctx = await fixture();
  const unselectedBefore = await ctx.btc.balanceOf(await ctx.unselected.getAddress());
  const sigs = await signatures(ctx);
  const tx = await ctx.settlement.settle(ctx.plan, ...sigs);
  const receipt = await tx.wait();
  assert.equal(await ctx.btc.balanceOf(await ctx.buyer.getAddress()), ctx.plan.baseAmount);
  assert.equal(await ctx.usdc.balanceOf(await ctx.seller.getAddress()), ctx.plan.quoteAmount);
  assert.equal(await ctx.btc.balanceOf(await ctx.unselected.getAddress()), unselectedBefore);
  const event = receipt.logs.map((log) => { try { return ctx.settlement.interface.parseLog(log); } catch { return null; } }).find((item) => item?.name === "SettlementExecuted");
  assert.equal(event.args.baseAmount, 80n * 10n ** 8n);
  assert.equal(event.args.residualBaseAmount, 20n * 10n ** 8n);
  await assert.rejects(ctx.settlement.settle(ctx.plan, ...sigs));
  const sameNonces = {
    ...ctx.plan,
    settlementId: keccak256(toUtf8Bytes("different-settlement")),
    coordinationDigest: keccak256(toUtf8Bytes("different-coordination")),
  };
  await assert.rejects(ctx.settlement.settle(sameNonces, ...(await signatures(ctx, sameNonces))));
});

test("mutation, wrong signer, and expiration invalidate authorization", async () => {
  const ctx = await fixture();
  const sigs = await signatures(ctx);
  const mutations = [
    { baseAmount: 79n * 10n ** 8n },
    { quoteAmount: ctx.plan.quoteAmount - 1n },
    { residualBaseAmount: ctx.plan.residualBaseAmount - 1n },
    { coordinationDigest: keccak256(toUtf8Bytes("tampered")) },
    { quoteToken: ctx.plan.baseToken },
    { buyer: await ctx.unselected.getAddress() },
    { seller: await ctx.unselected.getAddress() },
    { deadline: ctx.plan.deadline + 1n },
  ];
  for (const mutation of mutations) {
    await assert.rejects(ctx.settlement.settle({ ...ctx.plan, ...mutation }, ...sigs));
  }
  const wrongDomainSig = await ctx.buyerAuth.signTypedData({ ...ctx.domain, chainId: 1 }, types, ctx.plan);
  await assert.rejects(ctx.settlement.settle(ctx.plan, wrongDomainSig, sigs[1]));
  const wrongSeller = await ctx.unselectedAuth.signTypedData(ctx.domain, types, ctx.plan);
  await assert.rejects(ctx.settlement.settle(ctx.plan, sigs[0], wrongSeller));
  const block = await ctx.provider.getBlock("latest");
  const expired = { ...ctx.plan, deadline: BigInt(block.timestamp - 1), buyerNonce: 100n, sellerNonce: 101n };
  const expiredSigs = await signatures(ctx, expired);
  await assert.rejects(ctx.settlement.settle(expired, ...expiredSigs));
});

test("insufficient quote allowance rolls back the earlier base transfer", async () => {
  const ctx = await fixture({ quoteApproval: false });
  const sellerBaseBefore = await ctx.btc.balanceOf(await ctx.seller.getAddress());
  const buyerBaseBefore = await ctx.btc.balanceOf(await ctx.buyer.getAddress());
  await assert.rejects(ctx.settlement.settle(ctx.plan, ...(await signatures(ctx))));
  assert.equal(await ctx.btc.balanceOf(await ctx.seller.getAddress()), sellerBaseBefore);
  assert.equal(await ctx.btc.balanceOf(await ctx.buyer.getAddress()), buyerBaseBefore);
});
