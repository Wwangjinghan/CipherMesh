import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import {
  Contract, ContractFactory, JsonRpcProvider, NonceManager, formatEther, getCreateAddress, keccak256,
} from "ethers";
import {
  DEMO_BALANCES, POLICY_HASHES, PRIVATE_SETTLEMENT_DEPLOYMENT_SCHEMA, PRIVATE_SETTLEMENT_DOMAIN,
  PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID, atomicWrite, explorerAddress, explorerTransaction,
  hasRuntimeCode, publicRpcOrigin, readJson, shellQuote, validatePrivateSettlementSepoliaEnvironment,
} from "./private-settlement-sepolia-lib.mjs";

const contractsRoot = path.resolve(import.meta.dirname, "..");
const repository = path.resolve(contractsRoot, "..");
const simulation = process.env.PRIVATE_SETTLEMENT_SEPOLIA_LOCAL_SIMULATION === "1";
if (simulation) {
  const host = new URL(process.env.PRIVATE_SETTLEMENT_SEPOLIA_RPC_URL || "http://invalid").hostname;
  if (!new Set(["127.0.0.1", "localhost", "::1"]).has(host)) throw new Error("PRIVATE_SETTLEMENT_SEPOLIA_SIMULATION_REQUIRES_LOOPBACK_RPC");
}
const deploymentPath = simulation
  ? path.join(repository, ".runtime", "private-settlement", "sepolia-simulation-deployment.json")
  : path.join(repository, "deployments", "private-settlement-11155111.json");
const pendingPath = simulation
  ? path.join(repository, ".runtime", "private-settlement", "sepolia-simulation.pending.json")
  : path.join(repository, "deployments", "private-settlement-11155111.pending.json");
const runtimeConfigPath = path.join(repository, ".runtime", "private-settlement", simulation ? "sepolia-simulation-api.ps1" : "sepolia-api.ps1");
const configuration = validatePrivateSettlementSepoliaEnvironment(process.env);
const provider = new JsonRpcProvider(configuration.rpcUrl);
const network = await provider.getNetwork();
if (network.chainId !== PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID) {
  throw new Error(`PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID_MISMATCH:${network.chainId}`);
}
const deployer = configuration.deployer.connect(provider);
const artifact = (name) => JSON.parse(fs.readFileSync(path.join(contractsRoot, "artifacts", `${name}.json`), "utf8"));
const sourceCommit = execFileSync("git", ["rev-parse", "HEAD"], { cwd: repository, encoding: "utf8" }).trim();
if (!simulation) {
  const generatedDeploymentFiles = new Set([
    path.relative(repository, deploymentPath).replaceAll("\\", "/"),
    path.relative(repository, pendingPath).replaceAll("\\", "/"),
  ]);
  const dirtySourcePaths = execFileSync("git", ["status", "--porcelain", "--untracked-files=all"], {
    cwd: repository, encoding: "utf8",
  }).split(/\r?\n/).filter(Boolean).map((line) => line.slice(3).replaceAll("\\", "/"))
    .filter((file) => !generatedDeploymentFiles.has(file));
  if (dirtySourcePaths.length) {
    throw new Error(`PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYMENT_BLOCKED:SOURCE_WORKTREE_DIRTY:${dirtySourcePaths.join(",")}`);
  }
}

const minimumEth = { deployer: 10_000_000_000_000_000n, buyerA: 500_000_000_000_000n,
  buyerB: 500_000_000_000_000n, seller: 500_000_000_000_000n };
const nativeBalances = Object.fromEntries(await Promise.all(
  Object.entries(configuration.addresses).filter(([role]) => role !== "verifier").map(async ([role, address]) => [role, await provider.getBalance(address)]),
));
const underfunded = Object.keys(nativeBalances).filter((role) => nativeBalances[role] < minimumEth[role]);
if (underfunded.length) {
  throw new Error(`PRIVATE_SETTLEMENT_SEPOLIA_ETH_INSUFFICIENT:${JSON.stringify(Object.fromEntries(
    underfunded.map((role) => [role, { address: configuration.addresses[role], eth: formatEther(nativeBalances[role]) }]),
  ))}`);
}

const existing = readJson(deploymentPath);
if (existing && (existing.schema_version !== PRIVATE_SETTLEMENT_DEPLOYMENT_SCHEMA
    || existing.chain_id !== Number(PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID))) {
  throw new Error("PRIVATE_SETTLEMENT_SEPOLIA_EXISTING_DEPLOYMENT_SCHEMA_MISMATCH");
}
if (existing && existing.deployment_source_commit !== sourceCommit) {
  throw new Error("PRIVATE_SETTLEMENT_SEPOLIA_EXISTING_DEPLOYMENT_SOURCE_COMMIT_MISMATCH");
}
if (existing) {
  for (const [role, address] of Object.entries(configuration.addresses)) {
    if (existing.roles?.[role]?.toLowerCase() !== address.toLowerCase()) {
      throw new Error(`PRIVATE_SETTLEMENT_SEPOLIA_EXISTING_ROLE_MISMATCH:${role}`);
    }
  }
}
const pending = readJson(pendingPath) || { schema_version: `${PRIVATE_SETTLEMENT_DEPLOYMENT_SCHEMA}-pending`, chain_id: Number(PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID) };
function persistPending(key, value) { pending[key] = value; atomicWrite(pendingPath, pending); }

function deploymentEntry(address, receipt, code) {
  return {
    address, transaction_hash: receipt.hash, transaction_url: simulation ? null : explorerTransaction(receipt.hash),
    block_number: receipt.blockNumber, deployer: receipt.from, gas_used: receipt.gasUsed.toString(),
    runtime_code_hash: keccak256(code), address_url: simulation ? null : explorerAddress(address),
  };
}
async function validExisting(entry) {
  if (!entry?.address || !entry.runtime_code_hash) return false;
  const code = await provider.getCode(entry.address);
  return hasRuntimeCode(code) && keccak256(code) === entry.runtime_code_hash;
}
async function recoverPending(key) {
  const operation = pending[key];
  if (!operation?.address || !operation.transaction_hash) return null;
  let receipt = await provider.getTransactionReceipt(operation.transaction_hash);
  if (!receipt) receipt = await provider.waitForTransaction(operation.transaction_hash, configuration.confirmations);
  if (!receipt || receipt.status !== 1) throw new Error(`PRIVATE_SETTLEMENT_SEPOLIA_${key.toUpperCase()}_DEPLOYMENT_FAILED`);
  const code = await provider.getCode(operation.address);
  if (!hasRuntimeCode(code)) throw new Error(`PRIVATE_SETTLEMENT_SEPOLIA_${key.toUpperCase()}_CODE_MISSING`);
  return deploymentEntry(operation.address, receipt, code);
}
async function deployOrReuse(key, artifactName, args) {
  if (await validExisting(existing?.[key])) return { entry: existing[key], deployed: false };
  const recovered = await recoverPending(key);
  if (recovered) return { entry: recovered, deployed: true };
  const compiled = artifact(artifactName);
  const request = await new ContractFactory(compiled.abi, compiled.bytecode).getDeployTransaction(...args);
  const nonce = await provider.getTransactionCount(deployer.address, "pending");
  const fee = await provider.getFeeData();
  const gasPrice = fee.gasPrice ?? 1_000_000_000n;
  const transaction = { ...request, chainId: Number(PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID), nonce,
    gasLimit: await provider.estimateGas({ ...request, from: deployer.address }),
    maxFeePerGas: fee.maxFeePerGas ?? gasPrice * 2n,
    maxPriorityFeePerGas: fee.maxPriorityFeePerGas ?? 1_000_000_000n, type: 2 };
  const signed = await deployer.signTransaction(transaction);
  const hash = keccak256(signed);
  const address = getCreateAddress({ from: deployer.address, nonce });
  persistPending(key, { address, transaction_hash: hash });
  try { await provider.broadcastTransaction(signed); }
  catch (error) {
    if (!await provider.getTransaction(hash)) throw new Error(`PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYMENT_RESULT_UNKNOWN:${key}:${hash}`, { cause: error });
  }
  const receipt = await provider.waitForTransaction(hash, configuration.confirmations);
  if (!receipt || receipt.status !== 1) throw new Error(`PRIVATE_SETTLEMENT_SEPOLIA_${key.toUpperCase()}_DEPLOYMENT_FAILED`);
  const code = await provider.getCode(address);
  if (!hasRuntimeCode(code)) throw new Error(`PRIVATE_SETTLEMENT_SEPOLIA_${key.toUpperCase()}_CODE_MISSING`);
  return { entry: deploymentEntry(address, receipt, code), deployed: true };
}

const base = await deployOrReuse("mock_btc", "MockBTC", [deployer.address, DEMO_BALANCES.totalBaseSupply]);
const quote = await deployOrReuse("mock_usdc", "MockUSDC", [deployer.address, DEMO_BALANCES.totalQuoteSupply]);
const settlement = await deployOrReuse("settlement_v2", "CipherMeshBatchSettlementV2", [
  deployer.address, base.entry.address, quote.entry.address, configuration.addresses.verifier,
]);
const fundingSigner = new NonceManager(deployer);
const baseToken = new Contract(base.entry.address, artifact("MockBTC").abi, fundingSigner);
const quoteToken = new Contract(quote.entry.address, artifact("MockUSDC").abi, fundingSigner);
const v2 = new Contract(settlement.entry.address, artifact("CipherMeshBatchSettlementV2").abi, provider);
if (await baseToken.decimals() !== 8n || await quoteToken.decimals() !== 6n) throw new Error("PRIVATE_SETTLEMENT_SEPOLIA_TOKEN_DECIMALS_MISMATCH");
if ((await v2.verifierSigner()).toLowerCase() !== configuration.addresses.verifier.toLowerCase()
    || await v2.verifierEpoch() !== 1n) throw new Error("PRIVATE_SETTLEMENT_SEPOLIA_VERIFIER_CONFIGURATION_MISMATCH");

async function ensureTokenBalance(token, owner, required, label) {
  const current = await token.balanceOf(owner);
  if (current >= required) return { status: "REUSED", final_balance: current.toString() };
  const tx = await token.transfer(owner, required - current);
  const receipt = await tx.wait(configuration.confirmations);
  if (!receipt || receipt.status !== 1) throw new Error(`PRIVATE_SETTLEMENT_SEPOLIA_${label}_FUNDING_FAILED`);
  return { status: "CONFIRMED", final_balance: (await token.balanceOf(owner)).toString(),
    transaction_hash: receipt.hash, transaction_url: simulation ? null : explorerTransaction(receipt.hash),
    block_number: receipt.blockNumber, gas_used: receipt.gasUsed.toString() };
}
const funding = {
  buyer_a_base: await ensureTokenBalance(baseToken, configuration.addresses.buyerA, DEMO_BALANCES.buyerBaseAtoms, "BUYER_A_BASE"),
  buyer_a_quote: await ensureTokenBalance(quoteToken, configuration.addresses.buyerA, DEMO_BALANCES.buyerQuoteAtoms, "BUYER_A_QUOTE"),
  buyer_b_base: await ensureTokenBalance(baseToken, configuration.addresses.buyerB, DEMO_BALANCES.buyerBaseAtoms, "BUYER_B_BASE"),
  buyer_b_quote: await ensureTokenBalance(quoteToken, configuration.addresses.buyerB, DEMO_BALANCES.buyerQuoteAtoms, "BUYER_B_QUOTE"),
  seller_base: await ensureTokenBalance(baseToken, configuration.addresses.seller, DEMO_BALANCES.sellerBaseAtoms, "SELLER_BASE"),
};
const latest = await provider.getBlock("latest");
const record = {
  schema_version: PRIVATE_SETTLEMENT_DEPLOYMENT_SCHEMA, chain_id: Number(PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID),
  network: simulation ? "local-sepolia-chain-id-simulation" : "ethereum-sepolia", simulated: simulation,
  deployment_source_commit: sourceCommit, deployed_at: new Date(Number(latest.timestamp) * 1000).toISOString(),
  rpc_provider_origin: publicRpcOrigin(configuration.rpcUrl), confirmations: configuration.confirmations,
  compiler: { solidity: artifact("CipherMeshBatchSettlementV2").compiler, optimizer_enabled: true,
    optimizer_runs: 200, via_ir: true, evm_version: "prague", metadata_bytecode_hash: "ipfs" },
  eip712_domain: { ...PRIVATE_SETTLEMENT_DOMAIN, chainId: Number(PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID), verifyingContract: settlement.entry.address },
  roles: configuration.addresses, test_assets_only: true, unsafe_ezkl_research_prototype: true,
  mock_btc: base.entry, mock_usdc: quote.entry, settlement_v2: settlement.entry,
  token_decimals: { base: 8, quote: 6 }, pair_id: await v2.pairId(), verifier_epoch: Number(await v2.verifierEpoch()),
  policy_hashes: POLICY_HASHES, funding,
};
atomicWrite(deploymentPath, record);
if (fs.existsSync(pendingPath)) fs.unlinkSync(pendingPath);

fs.mkdirSync(path.dirname(runtimeConfigPath), { recursive: true });
const ps = (name, value) => `$env:${name} = ${shellQuote(value)}`;
fs.writeFileSync(runtimeConfigPath, [
  ps("PRIVATE_SETTLEMENT_RPC_URL", configuration.rpcUrl), ps("PRIVATE_SETTLEMENT_CHAIN_ID", Number(PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID)),
  ps("PRIVATE_SETTLEMENT_V2_CONTRACT", settlement.entry.address), ps("PRIVATE_SETTLEMENT_BASE_TOKEN", base.entry.address),
  ps("PRIVATE_SETTLEMENT_QUOTE_TOKEN", quote.entry.address), ps("PRIVATE_SETTLEMENT_POLICY_HASH", POLICY_HASHES.service),
  ps("PRIVATE_SETTLEMENT_INTENT_POLICY_HASH", POLICY_HASHES.intent), ps("PRIVATE_SETTLEMENT_POLICY_VERSION_HASH", POLICY_HASHES.version),
  ps("PRIVATE_SETTLEMENT_ALLOW_UNSAFE_EZKL", "1"), ps("PRIVATE_SETTLEMENT_OPERATOR_SUBMISSION_ENABLED", "0"),
  ps("PRIVATE_SETTLEMENT_INDEXER_START_BLOCK", settlement.entry.block_number),
  ps("PRIVATE_SETTLEMENT_IDEMPOTENCY_DB", path.join(repository, ".runtime", "private-settlement", "sepolia.sqlite3")),
  ps("EZKL_ARTIFACT_ROOT", path.join(repository, ".runtime", "zk-artifacts")),
  ps("EZKL_ARTIFACT_MANIFEST", path.join(repository, ".runtime", "zk-artifacts", "ezkl-bb-v1", "bollinger-band-v1", "manifest.json")),
  "# Set PRIVATE_SETTLEMENT_PERMIT_PRIVATE_KEY separately in this process; it must recover to the deployed verifier address.",
].join("\n") + "\n", { mode: 0o600 });

console.log(JSON.stringify({ status: simulation ? "PRIVATE_SETTLEMENT_SEPOLIA_LOCAL_SIMULATION_CONFIRMED" : "PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYMENT_CONFIRMED", chain_id: record.chain_id,
  source_commit: sourceCommit, rpc_provider_origin: record.rpc_provider_origin, roles: record.roles,
  contracts: { mock_btc: base.entry.address, mock_usdc: quote.entry.address, settlement_v2: settlement.entry.address },
  deployment_transactions: { mock_btc: base.entry.transaction_hash, mock_usdc: quote.entry.transaction_hash,
    settlement_v2: settlement.entry.transaction_hash }, pair_id: record.pair_id,
  verifier_epoch: record.verifier_epoch, runtime_config: runtimeConfigPath,
}, null, 2));
await provider.destroy();
