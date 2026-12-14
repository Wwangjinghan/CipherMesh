# CipherMesh Clearing Studio

Six desks approve their own transfers. Rehearse a limit change before signing, test atomic rollback, then choose what a reviewer needs to see.

| Evidence | Recording | Review files |
| --- | --- | --- |
| Limit change and selective disclosure | [32-second scenario](showcase/CipherMesh-challenge.mp4) | [One desk](showcase/CipherMesh-case.desk.json) · [Full run](showcase/CipherMesh-case.json) |
| Last transfer fails, approval restored, duplicate rejected | [32-second rollback](showcase/CipherMesh-demo.mp4) | [Full run](showcase/CipherMesh-receipt.json) · [Trace](showcase/rollback.png) |

The [offline kit](showcase/CipherMesh-Studio.zip) opens from `brief.html`. For a single approval, share the [read-only kit](showcase/CipherMesh-Reader.zip) and the intended desk JSON only. The full kit contains both complete demo books.

![Clearing Studio with six synthetic orders](showcase/start.png)

Switch between **Order depth** and the [allocation view](showcase/allocation.png) to see how the same orders clear. Hover over the depth chart to inspect the volume at a price. In the allocation view, each ribbon connects a matched buyer and seller, and its width represents the filled quantity. The [settlement view](showcase/end.png) shows the result of a separate interactive run.

## Pick a failure point

Open **Settlement lab** in the studio or use `CipherMesh.html?lang=en#experiment`. The initial example is the recorded rollback. Choosing a position only moves the input. **Run fresh batch** creates a separate experiment using local keys, proofs and a new EVM. The ten numbered controls inspect the transfer calls in the selected attempt.

The lab samples ephemeral identity sets before signing until the six fixed orders produce five fills, with a maximum of 32 attempts. This keeps the ten transfer positions available. The counterparties and call order may change from one session to another. The recorded sample is never overwritten.

1. The V2 contract transfers quote and then base for each fill. At position `n`, the studio approves the payer's cumulative debit through that call less one atom. This works when one payer appears several times. A quote atom is 0.000001 tUSDC and a base atom is 0.00000001 tBTC.
2. The failed transaction must make exactly `n - 1` successful nested transfers. The outer revert must leave token balances and allowances unchanged relative to the pre-call snapshot, with no retained logs.
3. A separate approval restores the full amount. Settlement must reconcile all balances. Resubmitting must fail before any transfer.
4. **Re-execute** checks the entire history in a new VM. After verification, choose A through F and save one desk’s proof. Studio checks the batch hash, owner and six verification steps before export. Drop the proof into the standalone reader. **Save full receipt** includes all six simulated orders, signatures and execution data. Use **Verify receipt** to inspect that file in a second copy of Studio.

The receipt uses `short-N` for a selected transfer. The original `short` action still means the final transfer. The verifier reconstructs the allowance from the fills. It rejects invalid positions and inconsistent histories.

## Rehearse a limit change

Open **Scenarios**. With six simulated desks, cap A at 75% of its original payment. 64 of 100 sizes pass. Reducing A’s order from 12 to 7.68 tBTC keeps total volume at 24 tBTC. At 50%, the best tested volume is 22.8 tBTC. These are results for this synthetic book only.

The deterministic browser planner uses the same V2 matcher for each candidate. It scales one order from 1% to 100%, floors to satoshis and deduplicates positive sizes. It keeps prices fixed at the submitted limits, recalculates the clearing price and checks every desk’s cap. The selected desk must receive a positive fill. Rank eligible candidates by total volume, breaking ties in favor of the largest remaining order. This is a bounded grid search. Other sizes may be feasible.

Only the risk step sees caps. Market and quantity calculations receive no signing keys. The supervisor selects a proposal for human review. Applying it recomputes the allocation using the same tie-break identities. Revising a signed batch uses a new set of identities and requires new signatures. The offline roles are deterministic functions, separate from the Python DynamicAgentRuntime.

**Import CSV** accepts a plain, unquoted file up to 4 KiB with header `side,quantity_tbtc,limit_tusdc,cap_tusdc`. Use 2–4 buy orders and 1–4 sell orders, quantities up to 100 tBTC with 8 decimals, prices on 100-unit ticks up to 500,000 and whole caps from 1 to 100 million. Use only synthetic data. A template is available in the import dialog.

![Recompute competing order sizes and compare allocations](showcase/scenario.png)

## Verify one desk

Open `dist/CipherMesh-Verify.html` offline. Its built-in example is A from the scenario film. Drop in a desk proof, expand each check and try changing a payment, proof coordinate or peer digest on a copy. The reader bundles the verification key, four typed schemas and one public desk sample. It runs without a VM, proving material or full receipt.

Studio can extract a desk proof from a settled run or an independently replayed full receipt. It exports the signed intent, signed allocation, public batch header, one Groth16 proof, and two ordered digests per other desk. The reader recomputes EIP-712 hashes, checks signatures and integer amounts, and verifies the BN254 pairing with Noble. It reinserts the desk’s intent and evidence into the two original V2 ordered hash arrays. These witnesses grow linearly with the desk count. The artwork is a visual cue only.

This establishes one local key’s authorization under the batch header and a self-declared limit proof. The reader cannot check every peer, fill, permit or settlement outcome. Batch totals, price, peer count and the disclosed desk’s identity and order remain visible. A recipient may infer information from aggregates. Full execution review requires the complete transcript.

## Run locally

Use Node 24 and npm from the studio directory. The install needs network access. The built HTML runs offline in a current desktop Edge or Chrome with no server, wallet extension, funded account or API keys.

```sh
npm ci
npm run build
```

Open `dist/CipherMesh.html` in a browser. Select **EN** for English. Click **Run demo** or take the controls.

1. Edit three to eight orders. Use two to four buyers and one to four sellers. Each desk can keep its self-declared quote limit out of the exported file.
2. Prove the limits. Open a desk, inspect its allocation and sign or decline. The other roles can be signed together with separate ephemeral keys.
3. Change a debit by one micro-tUSDC or withhold one satoshi of the last seller's allowance. Open the receipt to step through actual nested token calls.
4. Settle after exact allowances are restored. Check each token delta and the contract's zero balances. Try the identical batch again.
5. Export a JSON receipt. Open a fresh copy of the HTML and use **Verify receipt**. Alter a balance in the verification view to exercise the negative path.

The CLI verifies receipts generated by the matching build. The sample is from the film. Interactive runs generate new identities and intent ordering, so transfer counts and gas can differ.

```sh
npm run audit -- showcase/CipherMesh-receipt.json
npm run audit -- showcase/CipherMesh-case.json
npm run audit -- showcase/CipherMesh-case.desk.json
npm test
npm run smoke
npm run test:experiments
python parity.py
```

Smoke tests use installed Edge or the browser named by CHANNEL, such as chrome. The optional parity suite needs Python 3.11+ and compares 512 seeded order books with the repository's integer matcher. The CLI checks locally reconstructed transactions, signatures, proofs, approvals, post-state and events. Object keys can be reordered. Array order, field sets, values and types must match the reconstruction.

## What the receipt establishes

| Step | Execution |
| --- | --- |
| Matching | Integer port of the V2 matcher with max volume, midpoint clearing, pro-rata allocation and largest-remainder tie-breaking by intent ID |
| Limits | A fresh Groth16 proof per desk binds a public address and quote notional to a Poseidon commitment. The circuit range-checks the private ceiling, public amount and difference to 64 bits. |
| Authorization | Each temporary signer binds its policy commitment to IntentV2 and signs UserAllocationApprovalV2 for the concrete fills. The local permit signer issues BatchPermitV2. |
| Verification | The generated Solidity verifier runs as a separate VM call before the local permit. The unchanged V2 contract trusts the permit signer. Its signal field encodes order side here. No EZKL inference runs in Studio. |
| Settlement | Signed EIP-155 transactions execute the repository's compiled MockBTC, MockUSDC and CipherMeshBatchSettlementV2 contracts in EthereumJS. The VM observes nested transferFrom calls even when the outer transaction reverts. |
| Replay | A new VM re-derives the calldata from the order book, local artifacts and proof data. Every signature is checked against the reconstructed digest. The verifier compares the full resulting transcript. |

## Boundaries

- This is a single-device, synthetic pilot environment. One operator can access every simulated desk and change the input caps before approval. A consistent receipt cannot establish organizational identity, independent custody, external credit, or public-chain finality.
- The statement is about a self-declared ceiling, without a third-party policy registry. The exported JSON excludes the ceiling, salt and private keys. It contains addresses, orders, prices, amounts, signatures and trace data. Use test data only.
- Each batch starts a fresh VM with a fixed local timestamp, chain 31337 and simulated gas funds. Failed transactions still consume gas and sender transaction nonces. Rollback comparisons cover test token balances, allowances, batch status and V2 replay flags. Approval restoration is a separate transaction.
- The bundled public proving key is for development only. Its single-machine ceremony is unsuitable for production trust. `node setup.mjs --fresh` followed by `node build.mjs` makes a new development setup incompatible with existing evidence. The default build restores the pinned key. The Solidity source line endings are normalized for bytecode metadata compatibility with the filmed run.
- The app includes snarkjs and circomlib, a generated verifier, EthereumJS, ethers, Inter and IBM Plex Mono. See the dependency lock and the HTML notices template for sources and license texts. The new budget circuit and generated proving material use GPL-3.0. The original contracts retain their SPDX terms.
