import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { Wallet } from "ethers";
import {
  BASE_AMOUNT, QUOTE_AMOUNT, atomicWriteJson, deriveAndValidateRoles,
  hasContractCode, publicRpcHost, requireEnvironment,
} from "../scripts/deployment-lib.mjs";
import {
  DEMO_BALANCES, POLICY_HASHES, PRIVATE_SETTLEMENT_DOMAIN, PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID,
  publicRpcOrigin, validatePrivateSettlementSepoliaEnvironment,
} from "../scripts/private-settlement-sepolia-lib.mjs";

const privateKeys = {
  deployer: `0x${"11".repeat(32)}`,
  buyer: `0x${"22".repeat(32)}`,
  seller: `0x${"33".repeat(32)}`,
  submitter: `0x${"44".repeat(32)}`,
};
const environment = { TESTNET_RPC_URL: "https://secret-token@rpc.example/v3/private?key=hidden" };
for (const [role, privateKey] of Object.entries(privateKeys)) {
  const prefix = `TESTNET_${role.toUpperCase()}`;
  environment[`${prefix}_PRIVATE_KEY`] = privateKey;
  environment[`${prefix}_ADDRESS`] = new Wallet(privateKey).address;
}

test("deployment preflight is four-role, address-bound, and secret-safe", () => {
  assert.throws(() => requireEnvironment({}), /TESTNET_DEPLOYMENT_BLOCKED/);
  requireEnvironment(environment);
  const roles = deriveAndValidateRoles(environment);
  assert.equal(roles.buyer.address, environment.TESTNET_BUYER_ADDRESS);
  assert.throws(() => deriveAndValidateRoles({
    ...environment, TESTNET_BUYER_ADDRESS: environment.TESTNET_SELLER_ADDRESS,
  }), /TESTNET_BUYER_ADDRESS_MISMATCH/);
  assert.equal(publicRpcHost(environment.TESTNET_RPC_URL), "https://rpc.example");
  assert.equal(publicRpcHost(environment.TESTNET_RPC_URL).includes("secret-token"), false);
});

test("deployment constants use the documented token precision", () => {
  assert.equal(BASE_AMOUNT, 8_000_000_000n);
  assert.equal(QUOTE_AMOUNT, 2_400_000_000_000n);
  assert.equal(hasContractCode("0x"), false);
  assert.equal(hasContractCode("0x0000"), false);
  assert.equal(hasContractCode("0x6000"), true);
});

test("deployment record writes atomically without leaving a temporary file", () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "ciphermesh-deployment-"));
  const target = path.join(directory, "11155111.json");
  atomicWriteJson(target, { chain_id: 11155111, status: "CONFIRMED" });
  atomicWriteJson(target, { chain_id: 11155111, status: "REUSED" });
  assert.deepEqual(JSON.parse(fs.readFileSync(target, "utf8")), {
    chain_id: 11155111, status: "REUSED",
  });
  assert.deepEqual(fs.readdirSync(directory), ["11155111.json"]);
  fs.rmSync(directory, { recursive: true, force: true });
});

test("private settlement Sepolia preflight uses public MetaMask roles and one deployer key", () => {
  const deployerKey = `0x${"55".repeat(32)}`;
  const privateSettlement = {
    PRIVATE_SETTLEMENT_SEPOLIA_RPC_URL: "https://user:secret@rpc.example/v3/key?token=hidden",
    PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYER_PRIVATE_KEY: deployerKey,
    PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYER_ADDRESS: new Wallet(deployerKey).address,
    PRIVATE_SETTLEMENT_SEPOLIA_BUYER_A_ADDRESS: new Wallet(`0x${"66".repeat(32)}`).address,
    PRIVATE_SETTLEMENT_SEPOLIA_BUYER_B_ADDRESS: new Wallet(`0x${"77".repeat(32)}`).address,
    PRIVATE_SETTLEMENT_SEPOLIA_SELLER_ADDRESS: new Wallet(`0x${"88".repeat(32)}`).address,
    PRIVATE_SETTLEMENT_SEPOLIA_VERIFIER_ADDRESS: new Wallet(`0x${"99".repeat(32)}`).address,
    PRIVATE_SETTLEMENT_SEPOLIA_CONFIRMATIONS: "3",
  };
  assert.throws(() => validatePrivateSettlementSepoliaEnvironment({}), /DEPLOYMENT_BLOCKED/);
  const parsed = validatePrivateSettlementSepoliaEnvironment(privateSettlement);
  assert.equal(parsed.confirmations, 3);
  assert.equal(parsed.deployer.address, privateSettlement.PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYER_ADDRESS);
  assert.equal(publicRpcOrigin(privateSettlement.PRIVATE_SETTLEMENT_SEPOLIA_RPC_URL), "https://rpc.example");
  assert.throws(() => validatePrivateSettlementSepoliaEnvironment({
    ...privateSettlement, PRIVATE_SETTLEMENT_SEPOLIA_BUYER_B_ADDRESS: privateSettlement.PRIVATE_SETTLEMENT_SEPOLIA_BUYER_A_ADDRESS,
  }), /ROLES_MUST_BE_DISTINCT/);
});

test("private settlement deployment constants match the frozen V2 protocol", () => {
  assert.equal(PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID, 11155111n);
  assert.deepEqual(PRIVATE_SETTLEMENT_DOMAIN, { name: "CipherMeshPrivateSettlement", version: "2" });
  assert.equal(DEMO_BALANCES.buyerQuoteAtoms, 1_000_000_000_000n);
  assert.equal(DEMO_BALANCES.sellerBaseAtoms, 1_000_000_000n);
  for (const value of Object.values(POLICY_HASHES)) assert.match(value, /^0x[0-9a-f]{64}$/);
});
