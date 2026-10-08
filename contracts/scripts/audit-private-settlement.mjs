import fs from "node:fs";
import path from "node:path";
import { Contract, Interface, JsonRpcProvider, getAddress } from "ethers";
import {
  PRIVATE_SETTLEMENT_DEPLOYMENT_SCHEMA, PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID, atomicWrite,
  explorerTransaction, readJson,
} from "./private-settlement-sepolia-lib.mjs";

const contractsRoot = path.resolve(import.meta.dirname, "..");
const repository = path.resolve(contractsRoot, "..");
const deploymentPath = path.join(repository, "deployments", "private-settlement-11155111.json");
const outputPath = path.join(repository, ".runtime", "private-settlement", "sepolia-settlement-audit.json");
const rpcUrl = process.env.PRIVATE_SETTLEMENT_SEPOLIA_RPC_URL;
const txHash = process.env.PRIVATE_SETTLEMENT_TX_HASH;
if (!rpcUrl || !/^0x[0-9a-fA-F]{64}$/.test(txHash || "")) {
  throw new Error("PRIVATE_SETTLEMENT_AUDIT_BLOCKED:RPC_OR_TX_HASH_MISSING");
}
const deployment = readJson(deploymentPath);
if (!deployment || deployment.schema_version !== PRIVATE_SETTLEMENT_DEPLOYMENT_SCHEMA) {
  throw new Error("PRIVATE_SETTLEMENT_AUDIT_BLOCKED:DEPLOYMENT_RECORD_MISSING");
}
const provider = new JsonRpcProvider(rpcUrl);
if ((await provider.getNetwork()).chainId !== PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID) throw new Error("PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID_MISMATCH");
const receipt = await provider.getTransactionReceipt(txHash);
if (!receipt || receipt.status !== 1) throw new Error("PRIVATE_SETTLEMENT_RECEIPT_NOT_SUCCESSFUL");
const tokenInterface = new Interface(["event Transfer(address indexed from,address indexed to,uint256 value)"]);
const settlementArtifact = JSON.parse(fs.readFileSync(path.join(contractsRoot, "artifacts", "CipherMeshBatchSettlementV2.json"), "utf8"));
const settlementInterface = new Interface(settlementArtifact.abi);
const baseAddress = deployment.mock_btc.address.toLowerCase();
const quoteAddress = deployment.mock_usdc.address.toLowerCase();
const settlementAddress = deployment.settlement_v2.address.toLowerCase();
const baseTransfers = [];
const quoteTransfers = [];
const batchEvents = [];
const fillEvents = [];
for (const log of receipt.logs) {
  if (log.address.toLowerCase() === baseAddress || log.address.toLowerCase() === quoteAddress) {
    const parsed = tokenInterface.parseLog(log);
    const row = { from: parsed.args.from, to: parsed.args.to, atoms: parsed.args.value.toString(), log_index: log.index };
    (log.address.toLowerCase() === baseAddress ? baseTransfers : quoteTransfers).push(row);
  } else if (log.address.toLowerCase() === settlementAddress) {
    const parsed = settlementInterface.parseLog(log);
    if (parsed.name === "BatchSettled") batchEvents.push({
      batch_id: parsed.args.batchId, batch_hash: parsed.args.batchHash, pair_id: parsed.args.pairId,
      clearing_price: parsed.args.clearingPriceQuoteAtomsPerBaseAtom.toString(),
      total_base_atoms: parsed.args.totalBaseAtoms.toString(), total_quote_atoms: parsed.args.totalQuoteAtoms.toString(),
      participant_count: Number(parsed.args.participantCount), log_index: log.index,
    });
    if (parsed.name === "FillSettled") fillEvents.push({
      fill_index: parsed.args.fillIndex.toString(), buyer: parsed.args.buyer, seller: parsed.args.seller,
      quantity_base_atoms: parsed.args.quantityBaseAtoms.toString(), quote_amount_atoms: parsed.args.quoteAmountAtoms.toString(),
      buy_intent_id: parsed.args.buyIntentId, sell_intent_id: parsed.args.sellIntentId, log_index: log.index,
    });
  }
}
if (batchEvents.length !== 1 || fillEvents.length < 2) throw new Error("PRIVATE_SETTLEMENT_EVENTS_INCOMPLETE");
const baseTransferred = baseTransfers.reduce((sum, row) => sum + BigInt(row.atoms), 0n);
const quoteTransferred = quoteTransfers.reduce((sum, row) => sum + BigInt(row.atoms), 0n);
if (baseTransferred !== BigInt(batchEvents[0].total_base_atoms)
    || quoteTransferred !== BigInt(batchEvents[0].total_quote_atoms)) {
  throw new Error("PRIVATE_SETTLEMENT_TRANSFER_EVENT_MISMATCH");
}
const participants = [...new Set(fillEvents.flatMap((fill) => [getAddress(fill.buyer), getAddress(fill.seller)]))];
const erc20 = ["function balanceOf(address) view returns (uint256)"];
const base = new Contract(deployment.mock_btc.address, erc20, provider);
const quote = new Contract(deployment.mock_usdc.address, erc20, provider);
const beforeBlock = receipt.blockNumber - 1;
const balances = await Promise.all(participants.map(async (address) => ({
  address,
  base_before: (await base.balanceOf(address, { blockTag: beforeBlock })).toString(),
  base_after: (await base.balanceOf(address, { blockTag: receipt.blockNumber })).toString(),
  quote_before: (await quote.balanceOf(address, { blockTag: beforeBlock })).toString(),
  quote_after: (await quote.balanceOf(address, { blockTag: receipt.blockNumber })).toString(),
})));
const netBase = balances.reduce((sum, row) => sum + BigInt(row.base_after) - BigInt(row.base_before), 0n);
const netQuote = balances.reduce((sum, row) => sum + BigInt(row.quote_after) - BigInt(row.quote_before), 0n);
const contractBase = await base.balanceOf(deployment.settlement_v2.address, { blockTag: receipt.blockNumber });
const contractQuote = await quote.balanceOf(deployment.settlement_v2.address, { blockTag: receipt.blockNumber });
if (netBase !== 0n || netQuote !== 0n || contractBase !== 0n || contractQuote !== 0n) {
  throw new Error("PRIVATE_SETTLEMENT_CONSERVATION_FAILED");
}
const audit = {
  status: "PRIVATE_SETTLEMENT_SEPOLIA_SETTLEMENT_AUDITED", chain_id: Number(PRIVATE_SETTLEMENT_SEPOLIA_CHAIN_ID),
  transaction_hash: receipt.hash, transaction_url: explorerTransaction(receipt.hash), block_number: receipt.blockNumber,
  gas_used: receipt.gasUsed.toString(), balances, base_transfers: baseTransfers, quote_transfers: quoteTransfers,
  batch_settled: batchEvents[0], fills: fillEvents, net_base_atoms: netBase.toString(), net_quote_atoms: netQuote.toString(),
  settlement_contract_base_balance: contractBase.toString(), settlement_contract_quote_balance: contractQuote.toString(),
};
atomicWrite(outputPath, audit);
console.log(JSON.stringify({ ...audit, output_file: outputPath }, null, 2));
await provider.destroy();
