import fs from "node:fs";
import path from "node:path";
import { Wallet, getAddress, isAddress, keccak256, toUtf8Bytes } from "ethers";

export const PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID = 11155111n;
export const PRIVATE_SETTLEMENT_DEPLOYMENT_SCHEMA = "ciphermesh-private-settlement-sepolia-v2";
export const PRIVATE_SETTLEMENT_DOMAIN = Object.freeze({ name: "CipherMeshPrivateSettlement", version: "2" });
export const POLICY_HASHES = Object.freeze({
  service: keccak256(toUtf8Bytes("CIPHERMESH_PRIVATE_SETTLEMENT_SERVICE_BUNDLE_V1")),
  intent: keccak256(toUtf8Bytes("CIPHERMESH_PRIVATE_SETTLEMENT_INTENT_POLICY_V1")),
  version: keccak256(toUtf8Bytes("CIPHERMESH_PRIVATE_SETTLEMENT_SIGNAL_DIRECTION_V1")),
});
export const DEMO_BALANCES = Object.freeze({
  buyerBaseAtoms: 1_000_000n,
  buyerQuoteAtoms: 1_000_000_000_000n,
  sellerBaseAtoms: 1_000_000_000n,
  totalBaseSupply: 20_000_000_000n,
  totalQuoteSupply: 100_000_000_000_000n,
});

const PUBLIC_ADDRESS_FIELDS = Object.freeze([
  "PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYER_ADDRESS",
  "PRIVATE_SETTLEMENT_SEPOLIA_BUYER_A_ADDRESS",
  "PRIVATE_SETTLEMENT_SEPOLIA_BUYER_B_ADDRESS",
  "PRIVATE_SETTLEMENT_SEPOLIA_SELLER_ADDRESS",
  "PRIVATE_SETTLEMENT_SEPOLIA_VERIFIER_ADDRESS",
]);
const REQUIRED_FIELDS = Object.freeze([
  "PRIVATE_SETTLEMENT_SEPOLIA_RPC_URL",
  "PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYER_PRIVATE_KEY",
  ...PUBLIC_ADDRESS_FIELDS,
]);

export function validatePrivateSettlementSepoliaEnvironment(environment) {
  const missing = REQUIRED_FIELDS.filter((name) => !environment[name]?.trim());
  if (missing.length) throw new Error(`PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYMENT_BLOCKED:${missing.join(",")}`);
  const addresses = Object.fromEntries(PUBLIC_ADDRESS_FIELDS.map((name) => {
    const raw = environment[name];
    if (!isAddress(raw) || BigInt(raw) === 0n) throw new Error(`PRIVATE_SETTLEMENT_SEPOLIA_ADDRESS_INVALID:${name}`);
    return [name, getAddress(raw)];
  }));
  if (new Set(Object.values(addresses).map((value) => value.toLowerCase())).size !== PUBLIC_ADDRESS_FIELDS.length) {
    throw new Error("PRIVATE_SETTLEMENT_SEPOLIA_ROLES_MUST_BE_DISTINCT");
  }
  const deployer = new Wallet(environment.PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYER_PRIVATE_KEY);
  if (deployer.address.toLowerCase() !== addresses.PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYER_ADDRESS.toLowerCase()) {
    throw new Error("PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYER_ADDRESS_MISMATCH");
  }
  const confirmations = Number(environment.PRIVATE_SETTLEMENT_SEPOLIA_CONFIRMATIONS || "2");
  if (!Number.isSafeInteger(confirmations) || confirmations < 1 || confirmations > 64) {
    throw new Error("PRIVATE_SETTLEMENT_SEPOLIA_CONFIRMATIONS_INVALID");
  }
  return {
    rpcUrl: environment.PRIVATE_SETTLEMENT_SEPOLIA_RPC_URL,
    deployer,
    confirmations,
    addresses: {
      deployer: addresses.PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYER_ADDRESS,
      buyerA: addresses.PRIVATE_SETTLEMENT_SEPOLIA_BUYER_A_ADDRESS,
      buyerB: addresses.PRIVATE_SETTLEMENT_SEPOLIA_BUYER_B_ADDRESS,
      seller: addresses.PRIVATE_SETTLEMENT_SEPOLIA_SELLER_ADDRESS,
      verifier: addresses.PRIVATE_SETTLEMENT_SEPOLIA_VERIFIER_ADDRESS,
    },
  };
}

export function publicRpcOrigin(rpcUrl) {
  try {
    const url = new URL(rpcUrl);
    return `${url.protocol}//${url.host}`;
  } catch {
    return "invalid-rpc-url";
  }
}

export function hasRuntimeCode(code) {
  return typeof code === "string" && !/^0x0*$/i.test(code);
}

export function readJson(filePath) {
  return fs.existsSync(filePath) ? JSON.parse(fs.readFileSync(filePath, "utf8")) : null;
}

export function atomicWrite(filePath, value) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const temporary = `${filePath}.${process.pid}.tmp`;
  fs.writeFileSync(temporary, `${JSON.stringify(value, null, 2)}\n`, { flag: "wx" });
  fs.renameSync(temporary, filePath);
}

export function explorerAddress(address) {
  return `https://sepolia.etherscan.io/address/${address}`;
}

export function explorerTransaction(hash) {
  return `https://sepolia.etherscan.io/tx/${hash}`;
}

export function shellQuote(value) {
  return `'${String(value).replaceAll("'", "''")}'`;
}
