import fs from "node:fs";
import path from "node:path";
import { ContractFactory, JsonRpcProvider, Wallet, keccak256, toUtf8Bytes } from "ethers";

const contractsRoot = path.resolve(import.meta.dirname, "..");
const repository = path.resolve(contractsRoot, "..");
const runtime = path.join(repository, ".runtime", "private-settlement");
const rpcUrl = process.env.PRIVATE_SETTLEMENT_LOCAL_RPC || "http://127.0.0.1:8545";
const participantAddresses = process.argv.slice(2);
if (participantAddresses.length !== 3 || new Set(participantAddresses.map((value) => value.toLowerCase())).size !== 3) {
  throw new Error("Usage: node contracts/scripts/deploy-private-settlement-local.mjs <buyer-A-address> <buyer-B-address> <seller-address>");
}

const provider = new JsonRpcProvider(rpcUrl);
const network = await provider.getNetwork();
if (network.chainId !== 31337n) throw new Error(`Expected local chain 31337; got ${network.chainId}`);
const [deployerAddress] = await provider.send("eth_accounts", []);
const deployer = await provider.getSigner(deployerAddress);
const artifact = (name) => JSON.parse(fs.readFileSync(path.join(contractsRoot, "artifacts", `${name}.json`), "utf8"));
async function deploy(name, args) {
  const item = artifact(name);
  const contract = await new ContractFactory(item.abi, item.bytecode, deployer).deploy(...args);
  await contract.waitForDeployment();
  return contract;
}

const [buyerA, buyerB, seller] = participantAddresses;
const btc = await deploy("MockBTC", [deployerAddress, 20_000_000_000n]);
const usdc = await deploy("MockUSDC", [deployerAddress, 100_000_000_000_000n]);
const service = Wallet.createRandom();
const settlement = await deploy("CipherMeshBatchSettlementV2", [deployerAddress, await btc.getAddress(), await usdc.getAddress(), service.address]);

for (const address of [buyerA, buyerB]) {
  await (await btc.transfer(address, 1_000_000n)).wait();
  await (await usdc.transfer(address, 1_000_000_000_000n)).wait();
  await (await deployer.sendTransaction({ to: address, value: 1_000_000_000_000_000_000n })).wait();
}
await (await btc.transfer(seller, 1_000_000_000n)).wait();
await (await deployer.sendTransaction({ to: seller, value: 1_000_000_000_000_000_000n })).wait();

const policyHash = keccak256(toUtf8Bytes("CIPHERMESH_PRIVATE_SETTLEMENT_SERVICE_BUNDLE_V1"));
const intentPolicyHash = keccak256(toUtf8Bytes("CIPHERMESH_PRIVATE_SETTLEMENT_INTENT_POLICY_V1"));
const policyVersionHash = keccak256(toUtf8Bytes("CIPHERMESH_PRIVATE_SETTLEMENT_SIGNAL_DIRECTION_V1"));
fs.mkdirSync(runtime, { recursive: true });
const ps = (name, value) => `$env:${name} = '${String(value).replaceAll("'", "''")}'`;
const envLines = [
  ps("PRIVATE_SETTLEMENT_RPC_URL", rpcUrl), ps("PRIVATE_SETTLEMENT_CHAIN_ID", Number(network.chainId)),
  ps("PRIVATE_SETTLEMENT_V2_CONTRACT", await settlement.getAddress()), ps("PRIVATE_SETTLEMENT_BASE_TOKEN", await btc.getAddress()),
  ps("PRIVATE_SETTLEMENT_QUOTE_TOKEN", await usdc.getAddress()), ps("PRIVATE_SETTLEMENT_PERMIT_PRIVATE_KEY", service.privateKey),
  ps("PRIVATE_SETTLEMENT_POLICY_HASH", policyHash), ps("PRIVATE_SETTLEMENT_INTENT_POLICY_HASH", intentPolicyHash),
  ps("PRIVATE_SETTLEMENT_POLICY_VERSION_HASH", policyVersionHash), ps("PRIVATE_SETTLEMENT_ALLOW_UNSAFE_EZKL", "1"),
  ps("PRIVATE_SETTLEMENT_INTENT_TTL_SECONDS", "7200"), ps("PRIVATE_SETTLEMENT_BATCH_TTL_SECONDS", "7200"),
  ps("PRIVATE_SETTLEMENT_PERMIT_GRACE_SECONDS", "300"),
  ps("PRIVATE_SETTLEMENT_OPERATOR_SUBMISSION_ENABLED", "0"), ps("PRIVATE_SETTLEMENT_IDEMPOTENCY_DB", path.join(runtime, "private-settlement.sqlite3")),
  ps("EZKL_ARTIFACT_ROOT", path.join(repository, ".runtime", "zk-artifacts")),
  ps("EZKL_ARTIFACT_MANIFEST", path.join(repository, ".runtime", "zk-artifacts", "ezkl-bb-v1", "bollinger-band-v1", "manifest.json")),
].join("\n") + "\n";
fs.writeFileSync(path.join(runtime, "local-api.ps1"), envLines, { mode: 0o600 });
fs.writeFileSync(path.join(runtime, "local-addresses.json"), JSON.stringify({
  chainId: Number(network.chainId), rpcUrl, deployer: deployerAddress,
  buyerA, buyerB, seller, baseToken: await btc.getAddress(), quoteToken: await usdc.getAddress(),
  settlement: await settlement.getAddress(), verifierSigner: service.address,
}, null, 2) + "\n");
console.log(JSON.stringify({
  chainId: Number(network.chainId), rpcUrl, deployer: deployerAddress,
  buyerA, buyerB, seller, baseToken: await btc.getAddress(), quoteToken: await usdc.getAddress(),
  settlement: await settlement.getAddress(), verifierSigner: service.address,
  generatedLocalSecretFile: path.join(runtime, "local-api.ps1"),
}, null, 2));
await provider.destroy();
