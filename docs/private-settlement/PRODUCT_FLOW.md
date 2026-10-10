# Private Negotiation Product Flow

## Product position

CipherMesh is the product. **Private negotiation** is its primary transaction
entry, and **Private Batch Settlement** is the settlement capability inside
that workflow. The official browser route is:

```text
http://127.0.0.1:5173/private-negotiation
```

The main navigation contains Overview, Private negotiation, Privacy, Proof &
trust, and Evaluation. Agent tasks, bilateral fixtures, Legacy Netting and
Strategic Arena are retained as explicitly labelled research or compatibility
tools under Overview. They do not represent the security or settlement
semantics of the primary flow.

## End-to-end flow

1. Open Overview and choose **Create private negotiation**.
2. Connect one participant MetaMask wallet and confirm the configured network.
3. Enter integer-safe trade terms, upload a genuine EZKL proof JSON, review the
   IntentV2 typed data and sign it in MetaMask.
4. Repeat with Buyer A, Buyer B and Seller. Account changes clear the previous
   wallet's local signing prompt while server records remain queryable.
5. Submit the three signed intents. The isolated worker verifies each proof;
   the service separately checks wallet signatures, signal/side policy, token
   allowlist, integer quantity and price, nonce and deadline.
6. The deterministic integer matcher creates one uniform-price batch. Each
   participant sees their own original, filled and unfilled quantity, exact
   debit, credit, limits and fills.
7. Each wallet signs its exact AllocationV2. The service never signs for a
   participant and cannot silently replace a frozen allocation.
8. Each wallet approves the exact ERC-20 debit to the settlement contract.
9. After all signatures and funding are ready, a participant submits the
   frozen `settleBatch` calldata through MetaMask.
10. The page distinguishes transaction submission, receipt success, indexed
    BatchSettled/FillSettled events, personal history, and final balances.

## Evidence and trust layers

| Layer | What it establishes | What it does not establish |
| --- | --- | --- |
| EZKL proof | Bollinger circuit computation over public inputs and outputs | Intent identity, wallet, side, quantity, limit, tokens, fills or settlement |
| Application intent check | Wallet signature, policy, signal/side, tokens, integers, nonce and deadline | A circuit-level proof of those fields |
| BatchPermit | Trusted service attestation binding batch, evidence/check roots, policy, epoch and expiry | Direct onchain verification of EZKL |
| Settlement contract | Signatures, roots, limits, conservation, nonces, replay protection, allowance, balance and atomic transfers | Correctness of the offchain verifier beyond its signed permit |

The verifier service is a trust boundary. The current artifact declares
`check_mode=UNSAFE`. This is a research/testnet prototype and the settlement
contract does not verify the EZKL proof directly.

## State and recovery

The workflow status panel derives its stages from connected-wallet state,
in-memory signed drafts, Flask lifecycle records and indexed chain receipts.
The browser stores only the resumable batch ID, batch hash and known transaction
hash in `sessionStorage`. SQLite holds lifecycle and audit records according to
the backend retention policy. Confirmed calldata, participant addresses,
ERC-20 transfers, receipts and events are public onchain.

Recoveries are explicit:

- reconnect or unlock MetaMask;
- switch to the configured chain;
- select a signed participant wallet;
- replace an invalid proof or expired intent with a new signed intent;
- wait for missing AllocationV2 signatures;
- approve the exact debit or fund an insufficient test wallet;
- refresh a submitted receipt and sync events;
- retry unchanged calldata only when the recorded batch is safely retryable;
- start a new negotiation after expiry, cancellation or terminal completion.

## Local and Sepolia boundaries

Local operation uses a loopback Flask API, local test EVM and disposable test
assets. Sepolia uses public chain transactions and separate test-only wallets,
but Flask still runs locally because its proof, permit and relay surfaces do not
have production public authentication. Neither environment supports a
production privacy or security claim. See `LOCAL_RUNBOOK.md` and
`SEPOLIA_RUNBOOK.md` for commands and evidence requirements.
