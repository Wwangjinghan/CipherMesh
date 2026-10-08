# Private Settlement Sepolia Runbook

No deployment is performed by this document. Deployment requires a clean
tracked worktree, Sepolia RPC access, funded test-only wallets and separately
held deployer and verifier credentials.

Required public configuration uses the `PRIVATE_SETTLEMENT_SEPOLIA_*` prefix.
The deployer key is read only from
`PRIVATE_SETTLEMENT_SEPOLIA_DEPLOYER_PRIVATE_KEY`; the Flask permit key is set
separately as `PRIVATE_SETTLEMENT_PERMIT_PRIVATE_KEY`. The browser submission
path keeps `PRIVATE_SETTLEMENT_OPERATOR_SUBMISSION_ENABLED=0`.

```powershell
cd D:\CipherMesh\contracts
npm run deploy:private-settlement:sepolia
npm run verify:private-settlement:sepolia
```

The deployment record is `deployments/private-settlement-11155111.json` and the
ignored Flask configuration is
`.runtime/private-settlement/sepolia-api.ps1`. Deployment uses test ERC-20
assets with 8 base decimals and 6 quote decimals.

Run Flask and the frontend locally, then open
`http://127.0.0.1:5173/private-negotiation`. The browser connects participant
MetaMask wallets directly to Sepolia; the former parallel settlement route is
not part of the product interface.

After a successful wallet-submitted settlement, audit its public receipt:

```powershell
$env:PRIVATE_SETTLEMENT_TX_HASH = "0x<successful settleBatch transaction>"
npm run audit:private-settlement:sepolia
```

The audit checks token transfer totals, batch/fill events, participant balance
conservation and zero settlement-contract token balances. A broadcast or API
acceptance alone is not recorded as settlement success.

The current EZKL artifact uses `check_mode=UNSAFE`, proof verification remains
offchain, and the verifier service remains trusted. Sepolia evidence supports a
research prototype claim only.
