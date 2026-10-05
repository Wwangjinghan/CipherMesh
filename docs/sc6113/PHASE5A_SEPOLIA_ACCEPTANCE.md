# SC6113 Phase 5A — MetaMask and Sepolia acceptance record

Status at preparation time: **local MetaMask human acceptance pending user
clicks; Sepolia deployment and settlement not performed**. No address, hash,
block, explorer URL or screenshot is recorded here unless it came from an
observed transaction. The completed automated local-EVM evidence remains in
[Phase 4](PHASE4_FRONTEND.md).

The current EZKL artifact declares `check_mode=UNSAFE`. This phase is a course
testnet prototype. EZKL proves the configured public Bollinger computation;
the Flask service separately checks signed intent fields and signs the V2
permit. The Solidity contract trusts that active service signer and does not
verify an EZKL proof or cryptographically bind the circuit to an intent.

## 1. Human MetaMask acceptance preparation

The operator needs only three public MetaMask addresses. Never provide a seed
phrase or private key. Use accounts made solely for the course demo. The page
and Flask service remain bound to this computer: Vite listens on
`127.0.0.1:5173`, Flask defaults to `127.0.0.1:5080`, and Vite proxies the API.

From three public addresses `<BUYER_A>`, `<BUYER_B>`, and `<SELLER>`:

```powershell
cd D:\CipherMesh\contracts
npm run compile
npx ganache --server.host 127.0.0.1 --server.port 8545 --chain.chainId 31337 --wallet.totalAccounts 10 --logging.quiet
```

In a second terminal:

```powershell
cd D:\CipherMesh
node contracts/scripts/deploy-sc6113-local.mjs <BUYER_A> <BUYER_B> <SELLER>
. .runtime/sc6113/local-api.ps1
python -m src.sc6113_api
```

In a third terminal:

```powershell
cd D:\CipherMesh\frontend
npm run dev
```

Generate genuine proof files in a fourth terminal:

```powershell
cd D:\CipherMesh
python scripts/sc6113_generate_proof.py --side BUY --output .runtime/sc6113/buy-proof.json
python scripts/sc6113_generate_proof.py --side SELL --output .runtime/sc6113/sell-proof.json
```

The generated local deployer/verifier configuration and proof bodies are under
ignored `.runtime/`. The three user keys remain solely in MetaMask.

### Click-by-click acceptance checklist

1. Add or select `http://127.0.0.1:8545`, chain ID `31337`, and open
   `http://127.0.0.1:5173/sc6113`. Connect Buyer A. The page must show the
   configured V2 address from `.runtime/sc6113/local-addresses.json`, network
   31337, 0.01 tBTC and 1,000,000 tUSDC.
2. Load Buyer A: BUY 6 tBTC, limit 66,000, maximum pay 400,000 tUSDC,
   minimum receive 4.5 tBTC. Upload `buy-proof.json`. Review and sign
   `IntentV2`; MetaMask must show domain `CipherMeshSC6113`, version `2`, chain
   31337 and the displayed V2 contract.
3. Switch to Buyer B. The previous account's signing prompt must disappear.
   Confirm 0.01 tBTC and 1,000,000 tUSDC. Load Buyer B: BUY 4 tBTC, limit
   65,000, maximum pay 270,000 tUSDC, minimum receive 3 tBTC. Upload the BUY
   proof and sign IntentV2.
4. Switch to Seller. Confirm 10 tBTC and 0 tUSDC. Load Seller: SELL 8 tBTC,
   limit 64,000, maximum pay 8 tBTC, minimum receive 500,000 tUSDC. Upload
   `sell-proof.json` and sign IntentV2.
5. Submit the three staged intents. The service must run the real EZKL worker,
   then display `AWAITING_USER_SIGNATURES`, two fills and clearing price
   64,500 tUSDC/tBTC. An API acceptance response alone is not settlement.
6. Switch through the participants and compare the frozen allocations:

   | Wallet | Original | Filled | Unfilled | Exact debit | Exact credit |
   |---|---:|---:|---:|---:|---:|
   | Buyer A | 6 tBTC | 4.8 tBTC | 1.2 tBTC | 309,600 tUSDC (`309600000000` atoms) | 4.8 tBTC |
   | Buyer B | 4 tBTC | 3.2 tBTC | 0.8 tBTC | 206,400 tUSDC (`206400000000` atoms) | 3.2 tBTC |
   | Seller | 8 tBTC | 8 tBTC | 0 | 8 tBTC (`800000000` atoms) | 516,000 tUSDC (`516000000000` atoms) |

7. Each wallet signs its immutable `AllocationV2`. The progress must advance
   to 3/3 and `READY_TO_SUBMIT`. This signature is separate from IntentV2 and
   ERC-20 approval.
8. Buyer A approves exactly 309,600,000,000 quote atoms; Buyer B approves
   exactly 206,400,000,000 quote atoms; Seller approves exactly 800,000,000
   base atoms. Each approval must produce its own successful token receipt.
9. With a participant connected, click settlement and review the destination
   against the displayed V2 address. After MetaMask broadcasts, the page must
   say submitted/pending until the receipt and `BatchSettled` event are seen;
   only then may it show `CONFIRMED`.
10. Expected final balances are Buyer A 4.81 tBTC / 690,400 tUSDC, Buyer B
    3.21 tBTC / 793,600 tUSDC, and Seller 2 tBTC / 516,000 tUSDC. Flask history
    must show one fill per buyer and two fills for the seller. Token net deltas
    must be zero and the V2 contract must hold zero of both tokens.

For each click, capture the connected public address, visible state, and public
transaction hash. Do not capture MetaMask seed/private-key screens. A rejected
signature must leave its count unchanged. A reverted settlement remains
`FAILED_ONCHAIN`; retry is allowed only for the same still-valid frozen batch.
The record may be changed to “human acceptance passed” only after these wallet
operations are observed.

## 2. V2 Sepolia deployment path

The legacy `contracts/scripts/deploy-sepolia.mjs` deploys V1 and is not used.
Phase 5A adds a separate V2 command:

```powershell
cd D:\CipherMesh\contracts
npm run deploy:sc6113:sepolia
npm run verify:sc6113:sepolia
```

Required local environment variables are:

- `SC6113_SEPOLIA_RPC_URL` — Sepolia RPC URL; it may contain credentials and is
  never written to the public deployment record.
- `SC6113_SEPOLIA_DEPLOYER_PRIVATE_KEY` and matching public
  `SC6113_SEPOLIA_DEPLOYER_ADDRESS`.
- Public addresses `SC6113_SEPOLIA_BUYER_A_ADDRESS`,
  `SC6113_SEPOLIA_BUYER_B_ADDRESS`, and `SC6113_SEPOLIA_SELLER_ADDRESS`.
- `SC6113_SEPOLIA_VERIFIER_ADDRESS`, derived locally from the separately held
  Flask permit key. The private permit key is not read by the deployment
  script.
- Optional `SC6113_SEPOLIA_CONFIRMATIONS` (default 2).

The deployer and all three participants must be distinct, test-only wallets.
The deployer needs at least 0.01 Sepolia ETH; each participant needs at least
0.0005 Sepolia ETH for approval/signature-submission gas. The script does not
transfer native ETH. It checks chain ID `11155111`, role/key agreement, native
balances and a clean source tree before broadcasting.

It deploys tBTC (8 decimals), tUSDC (6 decimals), and
`CipherMeshBatchSettlementV2`, provisions the three public wallets with the
same amounts used by local acceptance, confirms `verifierSigner`,
`verifierEpoch=1`, pair ID, code presence and runtime code hashes, and writes:

- `deployments/sc6113-11155111.json`: public deployment receipts, gas, compiler
  settings, source commit, EIP-712 domain, roles, code hashes and explorer URLs;
- ignored `.runtime/sc6113/sepolia-api.ps1`: actual RPC and deployed addresses
  for the local Flask process. It deliberately omits the permit private key.

Before starting Flask, load that file, then set `SC6113_PERMIT_PRIVATE_KEY` in
the same local process. Its recovered address must equal the deployment
record's verifier. Keep `SC6113_OPERATOR_SUBMISSION_ENABLED=0`; the page uses a
participant's MetaMask transaction. Flask's default loopback bind must remain
unchanged. The deployment file records source commit and compiler settings for
public verification; an Etherscan “verified source” badge still requires an
actual deployment plus explorer verification and must not be claimed early.

After a successful MetaMask settlement, audit the public transaction without
entering any wallet key:

```powershell
$env:SC6113_SETTLEMENT_TX_HASH = "0x<actual successful settleBatch hash>"
cd D:\CipherMesh\contracts
npm run audit:sc6113:sepolia
```

The audit reads balances at `block-1` and the receipt block, decodes ERC-20
`Transfer`, `BatchSettled` and `FillSettled`, checks participant conservation
and zero V2 token balances, then writes ignored
`.runtime/sc6113/sepolia-settlement-audit.json`.

## 3. Checks completed without Sepolia credentials

The V2 deployment script was executed against an isolated local EVM using
Sepolia chain ID 11155111. This was a simulation, not a public deployment. It
successfully deployed all three contracts, provisioned the wallets and then
verified token decimals, owner, pair ID, verifier signer, epoch 1, deployment
receipts, code hashes and zero contract balances. Simulation artifacts and
addresses are ignored and have no Etherscan meaning.

The real deployment preflight currently stops before network access with these
missing inputs: RPC URL, deployer private key/address, two buyer addresses,
seller address and verifier address. No Sepolia transaction exists yet, so
there are no honest deployment addresses, public transaction links, balances,
gas results, screenshots or settlement evidence to place in this document.

Regression results after adding the deployment boundary:

- deployment preflight/unit tests: 5 passed;
- Solidity V1/V2, digest and adversarial tests: 12 passed, with the local V2
  success case using 521,698 gas;
- frontend component tests: 71 passed; lint, TypeScript checking and production
  build passed;
- Flask/lifecycle/matcher/V1 Python regressions: 25 passed;
- the complete genuine EZKL worker integration suite: 15 passed. Its settlement
  is local EVM evidence and is not a MetaMask or Sepolia claim.

## 4. Privacy and trust limits on Sepolia

Before settlement, MetaMask addresses, intent terms and proof bodies are known
to the local browser/service. The ordinary chain observer sees token funding
and approval amounts. Once `settleBatch` enters the mempool, calldata exposes
all submitted intents, evidence/check metadata, signatures, fills, deadlines
and participant addresses. Events expose batch/fill IDs, counterparties and
exact amounts. Final wallet balances and allowance changes are public.

The service can observe all submitted intent/proof data and can issue false
proof/check attestations if its permit key is compromised. Users still limit
movement with exact allocation signatures, contract checks and allowance, but
those controls do not make a false proof claim true. The contract owner can
rotate/revoke the verifier and is another trust root. This version provides
offchain intent handling before submission; it does not provide private
onchain calldata or production-grade ZK assurance.
