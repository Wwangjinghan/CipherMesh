import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import {
  Contract, ContractFactory, JsonRpcProvider, formatEther, getCreateAddress, keccak256,
} from "ethers";
import {
  BASE_AMOUNT, DEPLOYMENT_SCHEMA, QUOTE_AMOUNT, SEPOLIA_CHAIN_ID,
  atomicWriteJson, deploymentEntry, deriveAndValidateRoles,
  hasContractCode, publicRoleAddresses, publicRpcHost, readDeployment,
  requireEnvironment,
} from "./deployment-lib.mjs";

const contractsRoot = path.resolve(import.meta.dirname, "..");
const repository = path.resolve(contractsRoot, "..");
const deploymentPath = path.join(repository, "deployments", "11155111.json");
const pendingPath = path.join(repository, "deployments", "11155111.pending.json");
const confirmations = Number(process.env.TESTNET_CONFIRMATIONS || "2");

requireEnvironment(process.env);
const artifact = (name) => JSON.parse(
  fs.readFileSync(path.join(contractsRoot, "artifacts", `${name}.json`), "utf8"),
);
const provider = new JsonRpcProvider(process.env.TESTNET_RPC_URL);
const network = await provider.getNetwork();
if (network.chainId !== SEPOLIA_CHAIN_ID) {
  throw new Error(`TESTNET_CHAIN_ID_MISMATCH:${network.chainId}`);
}

const roles = deriveAndValidateRoles(process.env, provider);
const addresses = publicRoleAddresses(roles);
const balances = Object.fromEntries(await Promise.all(Object.entries(roles).map(async ([role, wallet]) => (
  [role, await provider.getBalance(wallet.address)]
))));
const minimumBalance = {
  deployer: 5_000_000_000_000_000n,
  buyer: 500_000_000_000_000n,
  seller: 500_000_000_000_000n,
  submitter: 1_000_000_000_000_000n,
};
const underfunded = Object.keys(roles).filter((role) => balances[role] < minimumBalance[role]);
if (underfunded.length) {
  const publicBalances = Object.fromEntries(underfunded.map((role) => [
    role, { address: addresses[role], balance_eth: formatEther(balances[role]) },
  ]));
  throw new Error(`TESTNET_BALANCE_INSUFFICIENT:${JSON.stringify(publicBalances)}`);
}

const sourceCommit = execFileSync("git", ["rev-parse", "HEAD"], {
  cwd: repository, encoding: "utf8",
}).trim();
const dirty = execFileSync("git", ["status", "--porcelain"], {
  cwd: repository, encoding: "utf8",
}).trim();
if (dirty) throw new Error("TESTNET_DEPLOYMENT_BLOCKED: deployment source working tree is dirty");

const existing = readDeployment(deploymentPath);
const pending = readDeployment(pendingPath) || {
  schema_version: "ciphermesh-sepolia-pending-v1",
  chain_id: Number(SEPOLIA_CHAIN_ID),
};
if (existing && existing.chain_id !== Number(SEPOLIA_CHAIN_ID)) {
  throw new Error("TESTNET_DEPLOYMENT_RECORD_CHAIN_MISMATCH");
}

async function validExisting(entry) {
  if (!entry?.address || !entry.runtime_code_hash) return false;
  const code = await provider.getCode(entry.address);
  return hasContractCode(code) && keccak256(code) === entry.runtime_code_hash;
}

function persistPending(key, value) {
  pending[key] = value;
  atomicWriteJson(pendingPath, pending);
}

async function confirmedPending(key) {
  const operation = pending[key];
  if (!operation?.address || !operation.transaction_hash) return null;
  let receipt = await provider.getTransactionReceipt(operation.transaction_hash);
  if (!receipt) {
    const transaction = await provider.getTransaction(operation.transaction_hash);
    if (!transaction) {
      throw new Error(
        `TESTNET_DEPLOYMENT_RESULT_UNKNOWN:${key}:${operation.transaction_hash}`,
      );
    }
    receipt = await provider.waitForTransaction(operation.transaction_hash, confirmations);
  }
  if (!receipt || receipt.status !== 1) throw new Error(`TESTNET_${key.toUpperCase()}_DEPLOYMENT_FAILED`);
  const code = await provider.getCode(operation.address);
  if (!hasContractCode(code)) throw new Error(`TESTNET_${key.toUpperCase()}_CODE_MISSING`);
  return deploymentEntry(operation.address, receipt, keccak256(code));
}

async function deployOrReuse(key, artifactName, args) {
  const prior = existing?.[key];
  if (await validExisting(prior)) return { entry: prior, deployed: false };
  const recovered = await confirmedPending(key);
  if (recovered) return { entry: recovered, deployed: true };
  const value = artifact(artifactName);
  const factory = new ContractFactory(value.abi, value.bytecode);
  const deployRequest = await factory.getDeployTransaction(...args);
  const nonce = await provider.getTransactionCount(addresses.deployer, "pending");
  const fee = await provider.getFeeData();
  const gasPrice = fee.gasPrice ?? 1_000_000_000n;
  const gasLimit = await provider.estimateGas({ ...deployRequest, from: addresses.deployer });
  const transactionRequest = {
    ...deployRequest,
    chainId: Number(SEPOLIA_CHAIN_ID),
    nonce,
    gasLimit,
    maxFeePerGas: fee.maxFeePerGas ?? gasPrice * 2n,
    maxPriorityFeePerGas: fee.maxPriorityFeePerGas ?? 1_000_000_000n,
    type: 2,
  };
  const signedTransaction = await roles.deployer.signTransaction(transactionRequest);
  const transactionHash = keccak256(signedTransaction);
  const address = getCreateAddress({ from: addresses.deployer, nonce });
  persistPending(key, { address, transaction_hash: transactionHash });
  try {
    await provider.broadcastTransaction(signedTransaction);
  } catch (error) {
    const observed = await provider.getTransaction(transactionHash);
    if (!observed) {
      throw new Error(`TESTNET_DEPLOYMENT_RESULT_UNKNOWN:${key}:${transactionHash}`, { cause: error });
    }
  }
  const contract = new Contract(address, value.abi, provider);
  await contract.waitForDeployment();
  const receipt = await provider.waitForTransaction(transactionHash, confirmations);
  if (!receipt || receipt.status !== 1) {
    throw new Error(`TESTNET_${key.toUpperCase()}_DEPLOYMENT_FAILED`);
  }
  const code = await provider.getCode(address);
  if (!hasContractCode(code)) {
    throw new Error(`TESTNET_${key.toUpperCase()}_CODE_MISSING`);
  }
  return { entry: deploymentEntry(address, receipt, keccak256(code)), deployed: true };
}

const mockBtc = await deployOrReuse("mock_btc", "MockBTC", [addresses.seller, BASE_AMOUNT]);
const mockUsdc = await deployOrReuse("mock_usdc", "MockUSDC", [addresses.buyer, QUOTE_AMOUNT]);
const settlement = await deployOrReuse("settlement", "CipherMeshTestnetSettlementV1", []);

const btc = new Contract(mockBtc.entry.address, artifact("MockBTC").abi, roles.seller);
const usdc = new Contract(mockUsdc.entry.address, artifact("MockUSDC").abi, roles.buyer);
if (await btc.decimals() !== 8n || await usdc.decimals() !== 6n) {
  throw new Error("TESTNET_TOKEN_DECIMALS_MISMATCH");
}
if (await btc.balanceOf(addresses.seller) < BASE_AMOUNT) {
  throw new Error("TESTNET_SELLER_TBTC_BALANCE_INSUFFICIENT");
}
if (await usdc.balanceOf(addresses.buyer) < QUOTE_AMOUNT) {
  throw new Error("TESTNET_BUYER_TUSDC_BALANCE_INSUFFICIENT");
}

async function ensureAllowance(token, ownerRole, spender, amount, label) {
  const owner = roles[ownerRole];
  const current = await token.allowance(owner.address, spender);
  if (current >= amount) return { status: "REUSED", amount: current.toString() };
  const transaction = await token.connect(owner).approve(spender, amount);
  const receipt = await transaction.wait(confirmations);
  if (!receipt || receipt.status !== 1) throw new Error(`TESTNET_${label}_APPROVAL_FAILED`);
  const finalAllowance = await token.allowance(owner.address, spender);
  if (finalAllowance < amount) throw new Error(`TESTNET_${label}_ALLOWANCE_INSUFFICIENT`);
  return {
    status: "CONFIRMED", amount: finalAllowance.toString(),
    transaction_hash: receipt.hash, block_number: receipt.blockNumber,
    gas_used: receipt.gasUsed.toString(),
  };
}

const sellerApproval = await ensureAllowance(
  btc, "seller", settlement.entry.address, BASE_AMOUNT, "SELLER_TBTC",
);
const buyerApproval = await ensureAllowance(
  usdc, "buyer", settlement.entry.address, QUOTE_AMOUNT, "BUYER_TUSDC",
);
const latest = await provider.getBlock("latest");
const record = {
  schema_version: DEPLOYMENT_SCHEMA,
  chain_id: Number(SEPOLIA_CHAIN_ID),
  network: "ethereum-sepolia",
  deployment_source_commit: sourceCommit,
  deployed_at: new Date(Number(latest.timestamp) * 1000).toISOString(),
  rpc_provider_host: publicRpcHost(process.env.TESTNET_RPC_URL),
  compiler: {
    solidity: artifact("CipherMeshTestnetSettlementV1").compiler,
    optimizer_enabled: true,
    optimizer_runs: 200,
    via_ir: true,
    evm_version: "prague",
    metadata_bytecode_hash: "ipfs",
  },
  roles: addresses,
  test_assets_only: true,
  residual_live_routed: false,
  mock_btc: mockBtc.entry,
  mock_usdc: mockUsdc.entry,
  settlement: settlement.entry,
  initialization: {
    seller_tbtc_balance: (await btc.balanceOf(addresses.seller)).toString(),
    buyer_tusdc_balance: (await usdc.balanceOf(addresses.buyer)).toString(),
    seller_tbtc_approval: sellerApproval,
    buyer_tusdc_approval: buyerApproval,
  },
};
atomicWriteJson(deploymentPath, record);
if (fs.existsSync(pendingPath)) fs.unlinkSync(pendingPath);

console.log(JSON.stringify({
  status: "DEPLOYMENT_CONFIRMED",
  network: record.network,
  chain_id: record.chain_id,
  latest_block: latest.number,
  rpc_provider_host: record.rpc_provider_host,
  roles: record.roles,
  balances_eth: Object.fromEntries(Object.entries(balances).map(([role, value]) => [role, formatEther(value)])),
  contracts: {
    mock_btc: record.mock_btc.address,
    mock_usdc: record.mock_usdc.address,
    settlement: record.settlement.address,
  },
  reused: {
    mock_btc: !mockBtc.deployed,
    mock_usdc: !mockUsdc.deployed,
    settlement: !settlement.deployed,
  },
  approvals: {
    seller_tbtc: sellerApproval.status,
    buyer_tusdc: buyerApproval.status,
  },
}, null, 2));
