import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { TypedDataEncoder, verifyTypedData } from "ethers";

const root = path.resolve(import.meta.dirname, "..", "..");
const vector = JSON.parse(fs.readFileSync(path.join(root, "protocol", "private-settlement", "test-vectors-v2.json"), "utf8"));
const types = {
  IntentV2: [
    { name: "intentId", type: "bytes32" }, { name: "owner", type: "address" },
    { name: "pairId", type: "bytes32" }, { name: "baseToken", type: "address" },
    { name: "quoteToken", type: "address" }, { name: "side", type: "uint8" },
    { name: "quantityBaseAtoms", type: "uint256" }, { name: "limitPriceQuoteAtomsPerBaseAtom", type: "uint256" },
    { name: "maxPayAtoms", type: "uint256" }, { name: "minReceiveAtoms", type: "uint256" },
    { name: "nonce", type: "uint256" }, { name: "deadline", type: "uint256" }, { name: "policyHash", type: "bytes32" },
  ],
  BatchV2: [
    { name: "batchId", type: "bytes32" }, { name: "pairId", type: "bytes32" },
    { name: "baseToken", type: "address" }, { name: "quoteToken", type: "address" },
    { name: "clearingPriceQuoteAtomsPerBaseAtom", type: "uint256" }, { name: "totalBaseAtoms", type: "uint256" },
    { name: "fillsHash", type: "bytes32" }, { name: "intentRoot", type: "bytes32" }, { name: "proofEvidenceRoot", type: "bytes32" },
    { name: "intentCheckRoot", type: "bytes32" }, { name: "deadline", type: "uint256" }, { name: "matcherVersion", type: "bytes32" },
  ],
  UserAllocationApprovalV2: [
    { name: "batchHash", type: "bytes32" }, { name: "owner", type: "address" }, { name: "allocationDigest", type: "bytes32" }, { name: "side", type: "uint8" },
    { name: "baseDebitAtoms", type: "uint256" }, { name: "baseCreditAtoms", type: "uint256" },
    { name: "quoteDebitAtoms", type: "uint256" }, { name: "quoteCreditAtoms", type: "uint256" },
    { name: "maxPayAtoms", type: "uint256" }, { name: "minReceiveAtoms", type: "uint256" },
    { name: "nonce", type: "uint256" }, { name: "deadline", type: "uint256" },
  ],
  BatchPermitV2: [
    { name: "batchHash", type: "bytes32" }, { name: "proofEvidenceRoot", type: "bytes32" },
    { name: "intentCheckRoot", type: "bytes32" }, { name: "policyHash", type: "bytes32" }, { name: "verifierEpoch", type: "uint256" }, { name: "permitNonce", type: "uint256" },
    { name: "issuedAt", type: "uint256" }, { name: "deadline", type: "uint256" },
  ],
};

test("TypeScript ethers reproduces all frozen Python EIP-712 digests and signers", () => {
  const objects: Record<string, any> = {
    IntentV2: vector.intent,
    BatchV2: vector.batch,
    UserAllocationApprovalV2: vector.allocation,
    BatchPermitV2: vector.permit,
  };
  for (const [primaryType, value] of Object.entries(objects)) {
    assert.equal(TypedDataEncoder.hash(vector.domain, { [primaryType]: types[primaryType as keyof typeof types] }, value), vector.digests[primaryType]);
  }
  for (const intent of vector.intents) {
    const signedFields = Object.fromEntries(Object.entries(intent).filter(([key]) => key !== "role"));
    assert.equal(TypedDataEncoder.hash(vector.domain, { IntentV2: types.IntentV2 }, signedFields), vector.intentDigests[intent.intentId]);
    assert.equal(verifyTypedData(vector.domain, { IntentV2: types.IntentV2 }, signedFields, vector.signatures.intents[intent.intentId]), vector.testOnlySigners[intent.role]);
  }
  assert.equal(verifyTypedData(vector.domain, { UserAllocationApprovalV2: types.UserAllocationApprovalV2 }, vector.allocation, vector.signatures.UserAllocationApprovalV2), vector.testOnlySigners.alice);
  assert.equal(verifyTypedData(vector.domain, { BatchPermitV2: types.BatchPermitV2 }, vector.permit, vector.signatures.BatchPermitV2), vector.testOnlySigners.service);
});
