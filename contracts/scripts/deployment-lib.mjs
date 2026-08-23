import fs from "node:fs";
import path from "node:path";
import { Wallet, parseUnits } from "ethers";

export const SEPOLIA_CHAIN_ID = 11155111n;
export const DEPLOYMENT_SCHEMA = "ciphermesh-sepolia-deployment-v1";
export const BASE_AMOUNT = parseUnits("80", 8);
export const QUOTE_AMOUNT = parseUnits("2400000", 6);

export const ROLE_ENVIRONMENT = Object.freeze({
  deployer: {
    privateKey: "TESTNET_DEPLOYER_PRIVATE_KEY",
    address: "TESTNET_DEPLOYER_ADDRESS",
  },
  buyer: {
    privateKey: "TESTNET_BUYER_PRIVATE_KEY",
    address: "TESTNET_BUYER_ADDRESS",
  },
  seller: {
    privateKey: "TESTNET_SELLER_PRIVATE_KEY",
    address: "TESTNET_SELLER_ADDRESS",
  },
  submitter: {
    privateKey: "TESTNET_SUBMITTER_PRIVATE_KEY",
    address: "TESTNET_SUBMITTER_ADDRESS",
  },
});

export const REQUIRED_ENVIRONMENT = Object.freeze([
  "TESTNET_RPC_URL",
  ...Object.values(ROLE_ENVIRONMENT).flatMap(({ privateKey, address }) => [privateKey, address]),
]);

export function requireEnvironment(environment) {
  const missing = REQUIRED_ENVIRONMENT.filter((name) => !environment[name]?.trim());
  if (missing.length) {
    throw new Error(`TESTNET_DEPLOYMENT_BLOCKED: ${missing.join(", ")}`);
  }
}

export function deriveAndValidateRoles(environment, provider = null) {
  return Object.fromEntries(Object.entries(ROLE_ENVIRONMENT).map(([role, names]) => {
    const wallet = new Wallet(environment[names.privateKey], provider);
    if (wallet.address.toLowerCase() !== environment[names.address].toLowerCase()) {
      throw new Error(`TESTNET_${role.toUpperCase()}_ADDRESS_MISMATCH`);
    }
    return [role, wallet];
  }));
}

export function publicRpcHost(rpcUrl) {
  try {
    const parsed = new URL(rpcUrl);
    return `${parsed.protocol}//${parsed.host}`;
  } catch {
    return "invalid-rpc-url";
  }
}

export function hasContractCode(code) {
  return typeof code === "string" && !/^0x0*$/i.test(code);
}

export function readDeployment(filePath) {
  if (!fs.existsSync(filePath)) return null;
  return JSON.parse(fs.readFileSync(filePath, "utf8"));
}

export function atomicWriteJson(filePath, value) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const temporary = `${filePath}.${process.pid}.tmp`;
  fs.writeFileSync(temporary, `${JSON.stringify(value, null, 2)}\n`, { flag: "wx" });
  fs.renameSync(temporary, filePath);
}

export function publicRoleAddresses(roles) {
  return Object.fromEntries(Object.entries(roles).map(([role, wallet]) => [role, wallet.address]));
}

export function deploymentEntry(address, receipt, runtimeCodeHash) {
  return {
    address,
    transaction_hash: receipt.hash,
    block_number: receipt.blockNumber,
    deployer: receipt.from,
    gas_used: receipt.gasUsed.toString(),
    code_verified: true,
    runtime_code_hash: runtimeCodeHash,
  };
}
