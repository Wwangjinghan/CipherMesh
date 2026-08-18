# P1-A Signed Intent Approval

`demo-signed` is an explicit local demonstration profile. It adds an
application-layer salted intent commitment, an EIP-712 approval signature,
public-key binding, and durable authorization-nonce consumption to the P0
approval gate. Existing profiles retain their original unsigned P0 behavior.

## Security boundary

- The backend stores only an EVM signer address and key metadata.
- A private key is read only by the local signer CLI from the environment
  variable named by `--key-env`.
- The CLI never accepts a private-key value as an argument and does not write
  it to a file, database, API request, log, or browser bundle.
- API operator authorization and recovered signer identity are both required.
- Signature verification, approval compare-and-swap, evidence persistence,
  and nonce consumption occur in one database transaction.
- The deterministic demo seed is never used for commitment salt,
  authorization nonce, signer key, proof nonce, task ID, or wallet derivation.

This is a **LOCAL DEMO SIGNER**. It is not institutional key custody, RBAC,
KMS/HSM integration, a ZK policy proof, a circuit-bound intent, private
matching, on-chain settlement, or production readiness.

## Prepare an isolated signed demo

Upgrade a disposable or backed-up database before using the new profile:

```powershell
python -m alembic upgrade head
```

Bind each business approver to a public address. These commands accept no
private-key material:

```powershell
python -m src.cli --profile demo-signed approval-key-bind `
  --approver-id agent-a-approver `
  --signer-address <APPROVER_A_PUBLIC_EVM_ADDRESS> `
  --key-version 1

python -m src.cli --profile demo-signed approval-key-bind `
  --approver-id agent-b-approver `
  --signer-address <APPROVER_B_PUBLIC_EVM_ADDRESS> `
  --key-version 1
```

Start the backend with the opt-in profile:

```powershell
python -m src.cli --profile demo-signed api
```

After the backend creates an approval request, invoke the isolated signer.
The environment variable value is intentionally not shown or stored in this
repository:

```powershell
python -m src.cli --profile demo-signed approval-sign-and-submit `
  --approval-id <APPROVAL_REQUEST_ID> `
  --decision approve `
  --key-env CIPHERMESH_APPROVER_A_PRIVATE_KEY `
  --operator-id agent-a-approver
```

The CLI fetches the protected signing package, recomputes Canonical Intent v1
and its salted commitment locally, checks the expected signer, displays the
exact asset/side/quantity/price/expiry, asks for confirmation, signs, and
submits only the signature envelope. Use `--yes` only for controlled local
automation.

## Canonical and signature versions

- Canonical intent: `CanonicalIntentV1`, closed ASCII schema, canonical
  non-exponent Decimal strings, UTC Unix seconds.
- Commitment: `KECCAK256_SALTED_CANONICAL_INTENT_V1`, fixed domain prefix,
  unambiguous length prefix, 32-byte CSPRNG salt.
- Signature: `EIP712_V1`, secp256k1 signer recovery with canonical low-s
  enforcement.
- Domain: `CipherMesh`, version `1`, local chain ID `31337`, no fabricated
  `verifyingContract`; the domain salt binds project, deployment, and
  environment.

The existing P0 `approval_digest`, artifact and constraint digests, Poseidon
Witness v2, ProofProvider, and exact Decimal netting remain unchanged.

## P1-A acceptance status

```text
P1-A Signed Intent Approval and Replay Protection
Status: VERIFIED
Automated acceptance: PASSED
Black-box negative acceptance: PASSED
Real-browser acceptance: PASSED
```

The final isolated `demo-signed` acceptance used two different temporary demo
signers. The Judge-facing UI showed `EIP712_V1`, a visible intent commitment,
key version `1`, matching expected and verified signer addresses, and a
consumed authorization nonce for both BUY 100 and SELL 80 approvals. The two
verified signer addresses were different. No private key, complete commitment
salt, complete authorization nonce, token, or authorization header is recorded
here.

The accepted business result was gross BUY 100 plus gross SELL 80, internal
match 80, residual BUY 20, residual SELL 0, and one completed Mock Router
execution job. An identical signature submission returned idempotent success.
Cross-request replay, a BUY 100 to BUY 120 commitment tamper, and submitting a
REJECT signature as APPROVE were rejected; the negative approval remained
pending, its nonce remained available, and it created no execution job.

The real-browser evidence source was **user-supplied real-browser
observation**. The user confirmed that the cryptographic evidence, Fixture
Proof, Mock Router, simulated-funds, not-private-matching, and no-production-key
custody boundaries were simultaneously visible, and that a refresh produced no
red browser-console errors. No screenshot file is claimed to be stored in this
repository.

Acceptance classification:

```text
P1A_ACCEPTED_WITH_NON_BLOCKING_UI_POLISH_ITEMS
```

The two deferred UI-only items are:

1. Format the current decimal netting-reduction value as `88.9%`.
2. For already approved/executed history, replace the red expired-request copy
   with a read-only authorization-window notice that does not imply the valid
   execution was revoked.

These items do not change the P1-A cryptographic, replay, accounting, approval,
or idempotency result and are intentionally not fixed in the freeze change.
