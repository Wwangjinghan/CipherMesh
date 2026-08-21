import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import {
  ContractFactory, JsonRpcProvider, Wallet, keccak256, parseEther, toUtf8Bytes,
} from "ethers";

const root = path.resolve(import.meta.dirname, "..");
const repository = path.resolve(root, "..");
const required = [
  "TESTNET_RPC_URL", "TESTNET_DEPLOYER_PRIVATE_KEY",
  "TESTNET_BUYER_PRIVATE_KEY", "TESTNET_SELLER_PRIVATE_KEY",
];
const missing = required.filter((name) => !process.env[name]);
if (missing.length) throw new Error(`TESTNET_DEPLOYMENT_BLOCKED: ${missing.join(", ")}`);
const artifact = (name) => JSON.parse(fs.readFileSync(path.join(root, "artifacts", `${name}.json`), "utf8"));
const provider = new JsonRpcProvider(process.env.TESTNET_RPC_URL);
if ((await provider.getNetwork()).chainId !== 11155111n) throw new Error("TESTNET_CHAIN_ID_MISMATCH");
const deployer = new Wallet(process.env.TESTNET_DEPLOYER_PRIVATE_KEY, provider);
const buyer = new Wallet(process.env.TESTNET_BUYER_PRIVATE_KEY, provider);
const seller = new Wallet(process.env.TESTNET_SELLER_PRIVATE_KEY, provider);
const confirmations = Number(process.env.TESTNET_CONFIRMATIONS || "2");

for (const participant of [buyer, seller]) {
  if ((await provider.getBalance(participant.address)) < parseEther("0.001")) {
    await (await deployer.sendTransaction({ to: participant.address, value: parseEther("0.002") })).wait(confirmations);
  }
}
const deploy = async (name, args = []) => {
  const value = artifact(name);
  const contract = await new ContractFactory(value.abi, value.bytecode, deployer).deploy(...args);
  const receipt = await contract.deploymentTransaction().wait(confirmations);
  return { contract, receipt };
};
const btcDeployment = await deploy("MockBTC", [seller.address, 100n * 10n ** 8n]);
const usdcDeployment = await deploy("MockUSDC", [buyer.address, 10_000_000n * 10n ** 6n]);
const settlementDeployment = await deploy("CipherMeshTestnetSettlementV1");
const btc = btcDeployment.contract;
const usdc = usdcDeployment.contract;
const settlement = settlementDeployment.contract;
const baseAmount = 80n * 10n ** 8n;
const quoteAmount = 80n * 65_000n * 10n ** 6n;
await (await btc.connect(seller).approve(await settlement.getAddress(), baseAmount)).wait(confirmations);
await (await usdc.connect(buyer).approve(await settlement.getAddress(), quoteAmount)).wait(confirmations);
const latest = await provider.getBlock("latest");
const plan = {
  settlementId: keccak256(toUtf8Bytes(`ciphermesh-sepolia-${Date.now()}`)),
  coordinationDigest: keccak256(toUtf8Bytes("CipherMesh frozen BUY100 SELL80 internal80 residual20")),
  buyer: buyer.address, seller: seller.address,
  baseToken: await btc.getAddress(), quoteToken: await usdc.getAddress(),
  baseAmount, quoteAmount, residualBaseAmount: 20n * 10n ** 8n,
  deadline: BigInt(latest.timestamp + 1800), buyerNonce: BigInt(Date.now()), sellerNonce: BigInt(Date.now() + 1),
  mechanismVersion: keccak256(toUtf8Bytes("ciphermesh-netting-v1")),
};
const domain = {
  name: "CipherMeshTestnetSettlement", version: "1", chainId: 11155111,
  verifyingContract: await settlement.getAddress(),
};
const types = { SettlementPlanV1: [
  ["settlementId", "bytes32"], ["coordinationDigest", "bytes32"],
  ["buyer", "address"], ["seller", "address"], ["baseToken", "address"],
  ["quoteToken", "address"], ["baseAmount", "uint256"], ["quoteAmount", "uint256"],
  ["residualBaseAmount", "uint256"], ["deadline", "uint256"], ["buyerNonce", "uint256"],
  ["sellerNonce", "uint256"], ["mechanismVersion", "bytes32"],
].map(([name, type]) => ({ name, type })) };
const before = {
  buyer_tbtc: (await btc.balanceOf(buyer.address)).toString(),
  seller_tbtc: (await btc.balanceOf(seller.address)).toString(),
  buyer_tusdc: (await usdc.balanceOf(buyer.address)).toString(),
  seller_tusdc: (await usdc.balanceOf(seller.address)).toString(),
};
const transaction = await settlement.settle(
  plan, await buyer.signTypedData(domain, types, plan), await seller.signTypedData(domain, types, plan),
);
const receipt = await transaction.wait(confirmations);
const event = receipt.logs.map((log) => { try { return settlement.interface.parseLog(log); } catch { return null; } })
  .find((item) => item?.name === "SettlementExecuted");
if (!event) throw new Error("TESTNET_EVENT_RECONCILIATION_FAILED");
const block = await provider.getBlock(receipt.blockNumber);
const after = {
  buyer_tbtc: (await btc.balanceOf(buyer.address)).toString(),
  seller_tbtc: (await btc.balanceOf(seller.address)).toString(),
  buyer_tusdc: (await usdc.balanceOf(buyer.address)).toString(),
  seller_tusdc: (await usdc.balanceOf(seller.address)).toString(),
};
const explorer = "https://sepolia.etherscan.io";
const record = {
  status: "CONFIRMED", network: "Ethereum Sepolia", chain_id: 11155111,
  test_assets_only: true, residual_live_routed: false,
  contracts: {
    settlement: await settlement.getAddress(), tBTC: await btc.getAddress(), tUSDC: await usdc.getAddress(),
  },
  deployment_tx_hashes: {
    settlement: settlementDeployment.receipt.hash, tBTC: btcDeployment.receipt.hash, tUSDC: usdcDeployment.receipt.hash,
  },
  internal_dvp: {
    tx_hash: receipt.hash, block_number: receipt.blockNumber, block_timestamp: block.timestamp,
    event_log_index: event.index, plan_digest: event.args.planDigest,
    base_amount: baseAmount.toString(), quote_amount: quoteAmount.toString(),
    residual_base_amount: plan.residualBaseAmount.toString(), balances_before: before, balances_after: after,
  },
  git_commit: execFileSync("git", ["rev-parse", "HEAD"], { cwd: repository, encoding: "utf8" }).trim(),
  explorer: {
    settlement: `${explorer}/address/${await settlement.getAddress()}`,
    transaction: `${explorer}/tx/${receipt.hash}`,
  },
};
const deploymentDir = path.join(repository, "deployments");
fs.mkdirSync(deploymentDir, { recursive: true });
fs.writeFileSync(path.join(deploymentDir, "11155111.json"), JSON.stringify(record, null, 2));
console.log(JSON.stringify({ status: record.status, chain_id: record.chain_id, contracts: record.contracts, tx_hash: receipt.hash }, null, 2));
