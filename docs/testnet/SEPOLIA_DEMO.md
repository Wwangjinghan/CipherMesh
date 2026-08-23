# Sepolia test-asset settlement demo

This opt-in release candidate settles only the internally matched 80 units of
the frozen `BUY 100 / SELL 80` fixture. It uses `tBTC` (8 decimals) and `tUSDC`
(6 decimals) with no real asset value. The residual BUY 20 remains an existing
`DurableMockRouter` execution and is not a live DEX fill.

## Boundary and flow

```text
DynamicAgentRuntime -> Human/Signed Approval -> Proof validation
-> Layer 2 Settlement -> immutable on-chain snapshot + outbox
-> buyer and selected-seller EIP-712 authorization
-> Sepolia adapter -> atomic tBTC/tUSDC DvP
-> receipt, event, plan-digest, and balance-delta reconciliation
```

`READY_TO_COMMIT`, a submitted transaction, and an RPC response are not
confirmation. `CONFIRMED` is stored only after the configured confirmation
count, the canonical `SettlementExecuted` event, matching plan digest, residual
fact, and exact four-party token deltas have all been reconciled.

## Reproduce locally without public network access

```powershell
Set-Location contracts
npm ci
npm test
npm run test:deployment

Set-Location ..
pytest tests/test_testnet_settlement.py -q -p no:cacheprovider
```

The contract tests run a local Ganache chain and verify atomicity, replay,
expiry, signer binding, mutation rejection, unselected-party isolation, and
rollback on insufficient allowance. They are local evidence, not Sepolia
deployment evidence.

## Configure public Sepolia explicitly

Select `CIPHERMESH_PROFILE=demo-testnet` and provide all variables documented in
`config/profiles/demo-testnet.env`. Private keys stay in the local process:

- `TESTNET_DEPLOYER_PRIVATE_KEY` is read only by the deployment script.
- `TESTNET_BUYER_PRIVATE_KEY` and `TESTNET_SELLER_PRIVATE_KEY` are read only by
  the deployment script for token approval and by
  `python -m src.testnet.cli sign` for the matching role.
- `TESTNET_SUBMITTER_PRIVATE_KEY` is read only by the adapter when explicitly
  submitting.
- no private-key field exists in the API, ORM, frontend, fixture, or deployment
record.

The deployment command is:

```powershell
Set-Location contracts
npm run deploy:sepolia
```

It requires four role-specific private keys and their separately configured
public addresses. Every derived address must match its configured address. The
script refuses non-Sepolia RPCs, underfunded roles, and a dirty source tree. It
never transfers ETH between roles. Existing deployment entries are reused only
after `eth_getCode` and the recorded runtime-code digest agree. A pending
transaction journal prevents an RPC timeout from causing an immediate second
deployment broadcast.

CLI operations:

```powershell
python -m src.testnet.cli prepare <settlement-id>
python -m src.testnet.cli sign <job-id> BUYER
python -m src.testnet.cli sign <job-id> SELLER
python -m src.testnet.cli submit <job-id>
python -m src.testnet.cli verify <job-id>
```

Configuration, RPC chain ID, and contract/token/principal addresses are checked
before submission. There is no fallback from a failed testnet transaction to a
mock on-chain success.

## Deployment evidence

`deployments/11155111.json` is created only from genuine deployment and token
approval receipts. It contains the three deployed addresses and transactions,
public role addresses, compiler configuration, source Git SHA, code digests,
and initialized balances/allowances. The later `prepare/sign/submit/verify`
flow supplies the settlement transaction, event, plan digest, and balance
reconciliation evidence. If any required environment or funded test account is
absent, the correct result is `TESTNET_DEPLOYMENT_BLOCKED`; no placeholder file
is created.
