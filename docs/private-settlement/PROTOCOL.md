# Private Batch Settlement Protocol

CipherMesh Private Batch Settlement is a non-custodial, integer-only batch
auction followed by one atomic multi-user delivery-versus-payment transaction.
The V2 contract keeps user assets in their wallets until settlement and moves
only the exact amounts authorized by each wallet.

## Product workflow

The primary CipherMesh path is `Overview` → `Create private negotiation` →
`/private-negotiation`. That workspace owns wallet connection, signed private
intents, genuine EZKL evidence verification, separate application checks,
deterministic batch matching, personal allocation authorization, exact ERC-20
allowance, atomic DvP submission, and receipt/history reconciliation.

There is no separate settlement page in the product navigation. Existing
`/private-negotiation/<session-id>` bilateral records remain readable as a
supporting capability and retain their original fixture-proof disclosures.

## Protocol identity

- EIP-712 name: `CipherMeshPrivateSettlement`
- EIP-712 version: `2`
- Domain isolation: runtime chain ID and deployed settlement contract
- Pair label: `CIPHERMESH_PRIVATE_SETTLEMENT_PAIR_V2`
- Matcher label: `CIPHERMESH_PRIVATE_SETTLEMENT_INTEGER_UNIFORM_V1`
- Batch label: `CIPHERMESH_PRIVATE_SETTLEMENT_BATCH_ID_V2`
- Allocation nonce label: `CIPHERMESH_PRIVATE_SETTLEMENT_ALLOCATION_NONCE_V2`
- Service policy label: `CIPHERMESH_PRIVATE_SETTLEMENT_SERVICE_BUNDLE_V1`
- Intent policy label: `CIPHERMESH_PRIVATE_SETTLEMENT_INTENT_POLICY_V1`
- Signal policy label: `CIPHERMESH_PRIVATE_SETTLEMENT_SIGNAL_DIRECTION_V1`

The canonical cross-language vector is
[`protocol/private-settlement/test-vectors-v2.json`](../../protocol/private-settlement/test-vectors-v2.json).
Python, TypeScript and Solidity tests consume this protocol asset directly.

## Evidence and authorization boundary

`ProofEvidence` records a genuine EZKL verification result, artifact identity,
public instances and decoded Bollinger signal. The current circuit constrains
the public Bollinger computation. It does not constrain an intent ID, wallet,
side, quantity, limit, nonce, commitment, fill or batch.

The verifier service separately performs `IntentCheck` validation, including
wallet signature recovery, signal-to-side policy, integer bounds, token pair,
nonce and deadline. A `BatchPermitV2` binds the final batch hash to the proof
evidence root, intent check root, service policy and verifier epoch. Solidity
verifies the service permit and user allocation signatures; it does not verify
the EZKL proof.

The current artifact declares `check_mode=UNSAFE`. This is a research/testnet
prototype with an experimental verification boundary. A compromised verifier
service can falsely attest proof or application checks, while contract checks,
allocation signatures and allowances still cap asset movement.

## Settlement invariants

- one base/quote pair and one uniform clearing price per batch;
- token amounts are integer smallest units;
- deterministic priority and residual allocation;
- every fill respects both signed limits and remaining order quantity;
- aggregate base and quote debits equal credits;
- intent, allocation, permit nonces and deadlines are contract checked;
- replay, duplicate batch, invalid permit and transfer failure revert atomically;
- standard ERC-20 test assets only; fee-on-transfer and rebasing tokens are unsupported.

The protocol identity migration deliberately invalidates earlier local V2
signatures, batch hashes and deployment records. They are not converted.
