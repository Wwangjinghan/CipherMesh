import fs from "node:fs";
import path from "node:path";
import { Contract, JsonRpcProvider, keccak256 } from "ethers";
import {
  SC6113_DEPLOYMENT_SCHEMA, SC6113_DOMAIN, SC6113_SEPOLIA_CHAIN_ID,
  explorerAddress, explorerTransaction, hasRuntimeCode, readJson,
} from "./sc6113-sepolia-lib.mjs";

const contractsRoot = path.resolve(import.meta.dirname, "..");
const repository = path.resolve(contractsRoot, "..");
const simulation = process.env.SC6113_SEPOLIA_LOCAL_SIMULATION === "1";
const deploymentPath = simulation
  ? path.join(repository, ".runtime", "sc6113", "sepolia-simulation-deployment.json")
  : path.join(repository, "deployments", "sc6113-11155111.json");
const rpcUrl = process.env.SC6113_SEPOLIA_RPC_URL;
if (!rpcUrl) throw new Error("SC6113_SEPOLIA_VERIFICATION_BLOCKED:SC6113_SEPOLIA_RPC_URL");
const record = readJson(deploymentPath);
if (!record || record.schema_version !== SC6113_DEPLOYMENT_SCHEMA) {
  throw new Error("SC6113_SEPOLIA_VERIFICATION_BLOCKED:DEPLOYMENT_RECORD_MISSING");
}
const provider = new JsonRpcProvider(rpcUrl);
if ((await provider.getNetwork()).chainId !== SC6113_SEPOLIA_CHAIN_ID) throw new Error("SC6113_SEPOLIA_CHAIN_ID_MISMATCH");
const artifact = (name) => JSON.parse(fs.readFileSync(path.join(contractsRoot, "artifacts", `${name}.json`), "utf8"));
const checks = {};
for (const [key, entry] of Object.entries({ mock_btc: record.mock_btc, mock_usdc: record.mock_usdc, settlement_v2: record.settlement_v2 })) {
  const receipt = await provider.getTransactionReceipt(entry.transaction_hash);
  const code = await provider.getCode(entry.address);
  if (!receipt || receipt.status !== 1 || !hasRuntimeCode(code) || keccak256(code) !== entry.runtime_code_hash) {
    throw new Error(`SC6113_SEPOLIA_ONCHAIN_MISMATCH:${key}`);
  }
  checks[key] = { address: entry.address, address_url: simulation ? null : explorerAddress(entry.address),
    transaction_hash: entry.transaction_hash, transaction_url: simulation ? null : explorerTransaction(entry.transaction_hash),
    block_number: receipt.blockNumber, gas_used: receipt.gasUsed.toString(), runtime_code_hash: keccak256(code) };
}
const base = new Contract(record.mock_btc.address, artifact("MockBTC").abi, provider);
const quote = new Contract(record.mock_usdc.address, artifact("MockUSDC").abi, provider);
const settlement = new Contract(record.settlement_v2.address, artifact("CipherMeshBatchSettlementV2").abi, provider);
const onchain = {
  base_decimals: Number(await base.decimals()), quote_decimals: Number(await quote.decimals()),
  base_token: await settlement.baseToken(), quote_token: await settlement.quoteToken(),
  owner: await settlement.owner(), verifier_signer: await settlement.verifierSigner(),
  verifier_epoch: Number(await settlement.verifierEpoch()), pair_id: await settlement.pairId(),
  contract_base_balance: (await base.balanceOf(record.settlement_v2.address)).toString(),
  contract_quote_balance: (await quote.balanceOf(record.settlement_v2.address)).toString(),
};
if (onchain.base_decimals !== 8 || onchain.quote_decimals !== 6
    || onchain.base_token.toLowerCase() !== record.mock_btc.address.toLowerCase()
    || onchain.quote_token.toLowerCase() !== record.mock_usdc.address.toLowerCase()
    || onchain.owner.toLowerCase() !== record.roles.deployer.toLowerCase()
    || onchain.verifier_signer.toLowerCase() !== record.roles.verifier.toLowerCase()
    || onchain.verifier_epoch !== record.verifier_epoch || onchain.pair_id.toLowerCase() !== record.pair_id.toLowerCase()) {
  throw new Error("SC6113_SEPOLIA_PROTOCOL_CONFIGURATION_MISMATCH");
}
console.log(JSON.stringify({ status: "SC6113_SEPOLIA_ONCHAIN_VERIFIED", chain_id: Number(SC6113_SEPOLIA_CHAIN_ID),
  simulated: simulation,
  eip712_domain: { ...SC6113_DOMAIN, chainId: Number(SC6113_SEPOLIA_CHAIN_ID), verifyingContract: record.settlement_v2.address },
  compiler: record.compiler, source_commit: record.deployment_source_commit, contracts: checks, onchain,
}, null, 2));
await provider.destroy();
