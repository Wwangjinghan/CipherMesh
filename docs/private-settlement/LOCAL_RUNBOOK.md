# Private Settlement Local Runbook

## Prepare contracts and wallets

Use three public MetaMask addresses. Never provide wallet private keys to the
application or deployment script.

```powershell
cd D:\CipherMesh\contracts
npm run compile
npx ganache --server.host 127.0.0.1 --server.port 8545 --chain.chainId 31337 --wallet.totalAccounts 10 --logging.quiet
```

In another terminal:

```powershell
cd D:\CipherMesh
node contracts/scripts/deploy-private-settlement-local.mjs <BUYER_A> <BUYER_B> <SELLER>
. .runtime/private-settlement/local-api.ps1
python -m src.private_settlement_api
```

The local deployment script explicitly writes a two-hour (`7200` second)
IntentV2 and frozen BatchV2 validity window to the ignored
`.runtime/private-settlement/local-api.ps1`. The AllocationV2 and
BatchPermitV2 deadlines extend from that frozen batch deadline by the configured
five-minute permit grace. This longer window is only for local, three-wallet
manual acceptance. Sepolia and other environments keep the shorter Flask
defaults unless their operator makes a separate explicit decision.

Start the UI:

```powershell
cd D:\CipherMesh\frontend
npm run dev
```

Generate genuine local proof bodies:

```powershell
cd D:\CipherMesh
python scripts/generate-private-settlement-proof.py --side BUY --output .runtime/private-settlement/buy-proof.json
python scripts/generate-private-settlement-proof.py --side SELL --output .runtime/private-settlement/sell-proof.json
```

Generate three independent proofs: one for Buyer A, one for Buyer B, and one
for Seller. Two proof files with the same signal are still distinct proof
submissions; do not reuse a proof body across intent IDs.

Open `http://127.0.0.1:5173/private-negotiation`. This is CipherMesh's primary
private transaction workspace. There is no separate settlement navigation
entry or parallel DApp route.

The visible workflow is wallet connection, IntentV2 signing, genuine EZKL
verification, application checks, deterministic matching, personal allocation
review/signing, exact allowance, wallet-submitted settlement and indexed history.

The Last wallet transaction panel is scoped to the current account, chain and
settlement contract. It is cleared when any of those change, so a Seller
approval hash cannot appear as Buyer A's current transaction. Its states mean:

- **submitted/broadcast**: MetaMask returned a hash; execution is still pending;
- **receipt success**: the configured chain mined the transaction with status
  `1`; an approval also requires a fresh allowance read before confirmation;
- **indexed CONFIRMED**: Flask observed the canonical `BatchSettled` event after
  its confirmation window and added it to history.

`Sync events` before a successful settlement reports that there is no successful
transaction to index. It does not turn a broadcast transaction into a confirmed
settlement.

Restarting Ganache discards the deployed contracts and token state. Run the
local deployment script again, restart Flask so it loads the newly generated
addresses, and reload the frontend. When Ganache is restarted with the same
chain ID, MetaMask may retain a cached account nonce; use MetaMask's account
activity reset for this local network if a fresh transaction reports a stale or
incorrect nonce. Do not reuse signed intents, allocations or permits from the
previous deployment.

Deadlines are calculated by Flask from the current chain block timestamp. The
browser clock is never used to choose the signed IntentV2 deadline. If a frozen
batch expires, existing ERC-20 approvals remain chain state until their owners
change them, while the old intent, allocation and permit cannot be reused.

Historical bilateral fixture sessions remain readable at
`/private-negotiation/<session-id>` as a supporting capability. They do not
replace the wallet-authorized batch settlement flow at `/private-negotiation`.

`PRIVATE_SETTLEMENT_ALLOW_UNSAFE_EZKL=1` is required for the current artifact.
This opt-in acknowledges the research artifact mode; it does not upgrade its
security properties.
