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

Open `http://127.0.0.1:5173/private-negotiation`. This is CipherMesh's primary
private transaction workspace. There is no separate settlement navigation
entry or parallel DApp route.

The visible workflow is wallet connection, IntentV2 signing, genuine EZKL
verification, application checks, deterministic matching, personal allocation
review/signing, exact allowance, wallet-submitted settlement and indexed history.

Historical bilateral fixture sessions remain readable at
`/private-negotiation/<session-id>` as a supporting capability. They do not
replace the wallet-authorized batch settlement flow at `/private-negotiation`.

`PRIVATE_SETTLEMENT_ALLOW_UNSAFE_EZKL=1` is required for the current artifact.
This opt-in acknowledges the research artifact mode; it does not upgrade its
security properties.
