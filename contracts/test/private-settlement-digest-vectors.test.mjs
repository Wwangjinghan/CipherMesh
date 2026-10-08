import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import ganache from "ganache";
import { AbiCoder, BrowserProvider, ContractFactory, TypedDataEncoder, keccak256, verifyTypedData } from "ethers";

const root = path.resolve(import.meta.dirname, "..", "..");
const vector = JSON.parse(fs.readFileSync(path.join(root, "protocol", "private-settlement", "test-vectors-v2.json"), "utf8"));
const artifact = JSON.parse(fs.readFileSync(path.join(import.meta.dirname, "..", "artifacts", "PrivateSettlementDigestHarness.json"), "utf8"));
const domain = vector.domain;
const types = {
  IntentV2: [
    ["intentId", "bytes32"], ["owner", "address"], ["pairId", "bytes32"],
    ["baseToken", "address"], ["quoteToken", "address"], ["side", "uint8"],
    ["quantityBaseAtoms", "uint256"], ["limitPriceQuoteAtomsPerBaseAtom", "uint256"],
    ["maxPayAtoms", "uint256"], ["minReceiveAtoms", "uint256"],
    ["nonce", "uint256"], ["deadline", "uint256"], ["policyHash", "bytes32"],
  ],
  BatchV2: [
    ["batchId", "bytes32"], ["pairId", "bytes32"], ["baseToken", "address"], ["quoteToken", "address"],
    ["clearingPriceQuoteAtomsPerBaseAtom", "uint256"], ["totalBaseAtoms", "uint256"],
    ["fillsHash", "bytes32"], ["intentRoot", "bytes32"], ["proofEvidenceRoot", "bytes32"], ["intentCheckRoot", "bytes32"],
    ["deadline", "uint256"], ["matcherVersion", "bytes32"],
  ],
  UserAllocationApprovalV2: [
    ["batchHash", "bytes32"], ["owner", "address"], ["allocationDigest", "bytes32"], ["side", "uint8"],
    ["baseDebitAtoms", "uint256"], ["baseCreditAtoms", "uint256"], ["quoteDebitAtoms", "uint256"],
    ["quoteCreditAtoms", "uint256"], ["maxPayAtoms", "uint256"], ["minReceiveAtoms", "uint256"],
    ["nonce", "uint256"], ["deadline", "uint256"],
  ],
  BatchPermitV2: [
    ["batchHash", "bytes32"], ["proofEvidenceRoot", "bytes32"], ["intentCheckRoot", "bytes32"],
    ["policyHash", "bytes32"], ["verifierEpoch", "uint256"], ["permitNonce", "uint256"], ["issuedAt", "uint256"], ["deadline", "uint256"],
  ],
};
const valueByType = {
  IntentV2: vector.intent,
  BatchV2: vector.batch,
  UserAllocationApprovalV2: vector.allocation,
  BatchPermitV2: vector.permit,
};
const ethersTypes = Object.fromEntries(Object.entries(types).map(([name, fields]) => [name, fields.map(([field, type]) => ({ name: field, type }))]));

test("fixed V2 vectors match ethers and recover the fixed test signers", () => {
  for (const [primaryType, value] of Object.entries(valueByType)) {
    assert.equal(TypedDataEncoder.hash(domain, { [primaryType]: ethersTypes[primaryType] }, value), vector.digests[primaryType]);
  }
  assert.equal(verifyTypedData(domain, { IntentV2: ethersTypes.IntentV2 }, vector.intent, vector.signatures.intents[vector.intent.intentId]), vector.testOnlySigners.alice);
  for (const intent of vector.intents) {
    const fields = Object.fromEntries(Object.entries(intent).filter(([key]) => key !== "role"));
    assert.equal(TypedDataEncoder.hash(domain, { IntentV2: ethersTypes.IntentV2 }, fields), vector.intentDigests[intent.intentId]);
    assert.equal(verifyTypedData(domain, { IntentV2: ethersTypes.IntentV2 }, fields, vector.signatures.intents[intent.intentId]), vector.testOnlySigners[intent.role]);
  }
  assert.equal(verifyTypedData(domain, { UserAllocationApprovalV2: ethersTypes.UserAllocationApprovalV2 }, vector.allocation, vector.signatures.UserAllocationApprovalV2), vector.testOnlySigners.alice);
  assert.equal(verifyTypedData(domain, { BatchPermitV2: ethersTypes.BatchPermitV2 }, vector.permit, vector.signatures.BatchPermitV2), vector.testOnlySigners.service);
});

test("digest-only Solidity harness agrees with ethers for all four V2 types", async () => {
  const rpc = ganache.provider({ logging: { quiet: true }, chain: { chainId: domain.chainId } });
  const provider = new BrowserProvider(rpc);
  const signer = await provider.getSigner(0);
  const harness = await new ContractFactory(artifact.abi, artifact.bytecode, signer).deploy();
  await harness.waitForDeployment();
  const runtimeDomain = { ...domain, verifyingContract: await harness.getAddress() };
  const cases = [
    ["hashIntent", "IntentV2", vector.intent],
    ["hashBatch", "BatchV2", vector.batch],
    ["hashAllocation", "UserAllocationApprovalV2", vector.allocation],
    ["hashPermit", "BatchPermitV2", vector.permit],
  ];
  for (const [method, primaryType, value] of cases) {
    const result = await harness[method](value);
    assert.equal(result, TypedDataEncoder.hash(runtimeDomain, { [primaryType]: ethersTypes[primaryType] }, value));
  }
  for (let i = 0; i < vector.fills.length; i += 1) {
    const { fillIndex: index, buyIntentId: buyId, sellIntentId: sellId, quantityBaseAtoms: quantity, priceQuoteAtomsPerBaseAtom: price, quoteAmountAtoms: quote } = vector.fills[i];
    assert.equal(
      await harness.hashFill(vector.batch.batchId, index, buyId, sellId, quantity, price, quote),
      vector.fillLeaves[i],
    );
  }
  assert.equal(keccak256(AbiCoder.defaultAbiCoder().encode(["bytes32[]"], [vector.fillLeaves])), vector.fillsRoot);
  assert.equal(await harness.hashFillLeaves(vector.fillLeaves), vector.fillsRoot);
  const orderedIntentDigests = [...vector.intents]
    .sort((a, b) => a.intentId.toLowerCase().localeCompare(b.intentId.toLowerCase()))
    .map((item) => vector.intentDigests[item.intentId]);
  assert.equal(keccak256(AbiCoder.defaultAbiCoder().encode(["bytes32[]"], [orderedIntentDigests])), vector.intentRoot);
  assert.equal(await harness.hashIntentDigests(orderedIntentDigests), vector.intentRoot);
  await rpc.disconnect();
});

test("mutating signed batch fields changes digest; expiry and nonce enforcement remain contract rules", () => {
  for (const mutation of vector.mutationVectors) {
    const type = mutation.primaryType;
    const changed = TypedDataEncoder.hash(mutation.domain, { [type]: ethersTypes[type] }, mutation.message);
    assert.equal(changed, mutation.digest, mutation.name);
    assert.notEqual(changed, vector.digests[type], mutation.name);
  }
});
