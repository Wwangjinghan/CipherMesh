# SC6113 Phase 2A — EZKL / intent-binding feasibility

Date: 2026-09-27. Branch: `feat/sc6113-private-batch-settlement`.

## Result

**Real proof generation and verification works. Proof-to-intent binding does
not.** The configured artifact proves a quantized Bollinger computation over
20 public price inputs. Its receipt metadata is checked by application code,
but order ID, intent amount/side, application witness commitment and the
receipt's `public_inputs` tuple are not the public inputs to that EZKL proof.
The same proof bytes were accepted after those metadata were associated with a
different intent/context.

## What is proved, checked separately, and not proved

| Value / claim | Evidence and code path | Classification |
|---|---|---|
| Bollinger circuit relation | `src/privacy/zk_model.py::BollingerBandModel.forward` computes mean, population standard deviation, upper/middle/lower bands, bandwidth and signal 0=HOLD, 1=BUY, 2=SELL. `src/privacy/ezkl_manager.py::export_onnx`, `generate_witness` and `prove_witness` build the model proof path; `src/privacy/ezkl_worker.py` PROVE/VERIFY calls `ezkl.prove` / `ezkl.verify` using the manifest-matched model/settings/VK/SRS. The actual verified proof below exposed 20 public price inputs and five public outputs in model order. | **Proved** for this compiled, quantized artifact and its public instance values. All inputs/outputs are public. Settings record `check_mode=UNSAFE` and `ignore_range_check_inputs_outputs=false`; this report makes no broader range-soundness claim. This says nothing about price-source authenticity. |
| Signal output for the example | The probe parsed the proof JSON's public outputs after raw EZKL verification: signal `1` (BUY), upper `3.2186279297`, middle `3.0880126953`, lower `2.9573974609`, bandwidth `0.0845947266`. `src/privacy/zk_model.py` defines the signal codes. | **Proved** as the output of that circuit evaluation, subject to correct artifact-specific public-instance decoding. |
| Proof validity / artifact identity | `src/privacy/ezkl_artifacts.py::load_and_validate_manifest` checks manifest digest, circuit/model versions and hashes of ONNX, settings, compiled circuit, SRS, PK and VK. `src/privacy/ezkl_worker_client.py::_validate_manifest` applies it before prove/verify. Real integration coverage: `tests/integration/test_ezkl_real.py::test_real_ezkl_worker_setup_prove_verify_stability`. | **Verified at runtime** by genuine EZKL calls and artifact manifest validation. It is not an intent check. |
| Task/order/witness/public-input/version/nonce/expiry equality | `src/privacy/proof_provider.py::_BoundProvider._check_binding` compares `ProofReceipt` fields with `VerificationContext`. `src/layer2_cow/gateway.py::submit_intent` constructs that context from the submitted `Intent`; one-sided edits fail before worker verification. | **Application-layer check**, not a circuit constraint. If both receipt and expected context are changed consistently, this layer accepts the new metadata and the same proof is re-verified. |
| `ProofRequest.public_inputs` and `witness_commitment` | `src/agents/orchestrator.py` fills the tuple using `witness_to_field_elements(witness)` and the Poseidon `witness_hash`. `EZKLProofProvider.prove` calls `client.prove(prices=...)` and separately copies that tuple/hash into the receipt. Worker PROVE receives only prices (`src/privacy/ezkl_worker.py`, `EzklManager.generate_witness`). In the probe the receipt tuple was `[101,202,303]`, while actual proof JSON contained 20 model inputs plus five outputs. | **Receipt/request metadata only** in this path. The manifest's `poseidon-fields-v2` schema label does not wire the Poseidon witness into the ONNX circuit. |
| Intent ID, side, amount, limit, signal declaration | `ProofReceipt` has task/order metadata but no typed intent side, amount or limit fields. `EZKLProofProvider.verify` ignores arbitrary receipt metadata. Provider context only covers task/order/hash/IO/version/nonce/expiry. | **Not proved or checked by EZKLProofProvider.** `Intent` side/amount/limit can be checked separately. The generic coordinated Runtime has `src/layer2_cow/lifecycle.py::validate_coordinated_approval`, which compares side/quantity/limit for coordinated HITL intents; this is a separate conditional application check, not a property of EZKL. SC6113 must implement its own signed-intent check. |
| Matching or settlement | No matching result, fill, token amount, wallet signature or settlement batch is an input to `BollingerBandModel` or the current worker proof request. | **Not proved.** Require user signatures and a separate service permit/batch policy. |

## Real proof evidence and reproduction

Environment used: Windows 11, CPython 3.13.7, EZKL 23.0.5, Torch 2.9.1+cpu,
ONNX 1.21.0. Local bundle manifest:

```text
.runtime/zk-artifacts/ezkl-bb-v1/bollinger-band-v1/manifest.json
artifact_kind: real_ezkl
manifest_digest: df4cc7a04a2a4c51dadb8acd42d0df91525cb5ba12b45e0eeb35fc86c693b340
circuit/model: ezkl-bb-v1 / bollinger-band-v1
EZKL: 23.0.5; VK/SRS and settings matched by bundle digest checks
settings: input/output visibility Public; output scales [13,13,13,13,13]
```

The existing real demo path was run:

```powershell
python -m src.cli --profile demo-real-zk zk-demo
```

It completed with `terminal_status=SUCCEEDED`, `proof_provider=ezkl`, and
events `PROOF_CREATED`, `INTENT_SUBMITTED`, `SETTLEMENT_CREATED` and
`EXECUTION_JOB_CREATED`. The flow uses simulated funds and Mock Router; this
is evidence only for real proof generation/verification in the existing
off-chain path, not for SC6113 binding or on-chain settlement.

Focused, reproducible proof plus rebinding probe:

```powershell
python experiments/ezkl/sc6113_binding_probe.py
```

Observed on the final probe run: generated proof SHA-256
`b0ae223668f5b84f20ad7ffb7cdd2047d57f45d185b738bfed65fe3c8f11ac8e`, 24,172
bytes; prove 3.019 s; direct raw EZKL verification `true` in 1.781 s; provider
verification (application context plus real EZKL) `true` in 1.895 s. The
public signal was decoded from the raw little-endian EZKL instances using the
manifest-matched output scale 13; the display helper field was not used as the
authority. Timings are local wall-clock measurements and will vary. The script exits nonzero if
the real proof fails, the decoded example signal is not BUY, or expected
counterexample behavior changes.

Existing real integration test was also run:

```powershell
pytest -q -m ezkl tests/integration/test_ezkl_real.py -p no:cacheprovider
```

Result: `1 passed in 31.33s`. This test creates/setup/proves/verifies real EZKL
artifacts under pytest's temporary directory, tests BUY/HOLD/SELL proof inputs,
rejects a changed proof receipt digest at the provider check, rejects altered
receipt public-input metadata at the application context check, and rejects a
changed verifying key. The focused probe additionally recomputes the receipt
proof digest after corrupting the EZKL proof body and confirms that the real
worker verifier rejects it.

For a clean machine, `requirements-ezkl.txt` pins the one-time environment.
`python -m src.cli --profile demo-real-zk zk-demo` calls
`src/cli.py::_prepare_real_zk`; if the manifest is absent it invokes worker
SETUP, which exports ONNX, generates/calibrates settings, compiles the circuit,
generates SRS and keys, then persists a digest-validated bundle. Run the probe
after setup. No network RPC is needed for this proof test.

The local bundle is ignored by `.gitignore` under `.runtime/` (the alternative
`zk_artifacts/` path and model/key suffixes are also ignored). `pk.key` was
157,362,195 bytes; it is a proving artifact, not a wallet private key, but it
and the other generated model/proof files must not be committed. No private
wallet key, mnemonic or business data was used or added. Manifest
`generator_code_commit` is present in local Git object history; environment
versions are recorded in the manifest. Re-setup is reproducible in the pinned
environment, though proof bytes are randomized and need not match this digest.

## Rebinding counterexamples

All positive cases below use the exact same proof bytes and re-run actual EZKL
verification. A “provider accepted” case includes both `_BoundProvider`'s
application metadata comparison and the EZKL worker verify unless noted.

| Attempt | Application/provider result | What it shows |
|---|---|---|
| Change receipt `order_id` only | Rejected immediately: `ORDER_ID_MISMATCH`; no EZKL call (0.001 s). | Context comparison catches inconsistent metadata. |
| Change receipt and expected `order_id` to another intent | Accepted; real proof verification passed (~1.90 s). | The same proof can be rebound to another intent ID. |
| Change receipt witness commitment only | Rejected: `WITNESS_COMMITMENT_MISMATCH`; no EZKL call. | One-sided metadata edit is detected. |
| Change receipt and expected witness commitment and public-input tuple | Accepted; real proof verification passed (~1.89 s). | Those receipt fields are not linked to the proof's actual public instances. |
| Change receipt `public_inputs` only | Rejected: `PUBLIC_INPUTS_MISMATCH`; no EZKL call. | Again, application consistency only. |
| Keep receipt/proof and change submitted `Intent.side`, `.amount`, `.limit_price` | Provider accepted after real EZKL verify (~1.91 s). | Those fields are absent from `VerificationContext`. The separate coordinated HITL branch may reject them; this provider result does not. |
| Add/change receipt metadata to `claimed_signal=SELL`, `intent_side=SELL`, amount and limit | Provider accepted after real EZKL verify (~1.91 s); proof's public signal remains 1 (BUY). | Arbitrary metadata is not proof input and does not affect `_BoundProvider`. A gate must read the proof output, not metadata. |
| Corrupt an EZKL proof-body byte and recompute the receipt proof digest | Rejected: `EZKL_VERIFY_FAILED`; the real worker verifier ran (~1.75 s). | This reaches cryptographic verification, unlike rejecting a stale receipt digest. |

There is therefore a “valid proof, attached to another intent” possibility in
the current provider envelope. The proof remains valid because it attests to
the same public price-window computation. Current `submit_intent` also checks
other application conditions; for coordinated intents the HITL approval binds
side/quantity/limit. These controls can block specific requests, but they do
not transform the Bollinger proof into an intent-bound proof.

## Recommended Phase 2 minimum gate and permit

Keep two independently auditable records:

1. **`EzklSignalEvidence`** — exact proof digest, validated manifest digest,
   circuit/model versions, canonical public-instance digest, decoded signal,
   verifier result and verification time. Parse canonical instances according
   to a schema tied to the manifest; do not trust a separately mutable signal
   field. Reject unknown manifest/schema, invalid proof, wrong output count or
   malformed/ambiguous signal encoding.
2. **`IntentPolicyCheck`** — user-signed `intentDigest`, recovered signer,
   order ID, side, quantity, limit, pair, nonce/deadline, `proofDigest`, checked
   signal and policy version. Enforce signal/side rule (BUY=1, SELL=2; HOLD is
   no-trade) and course limits here. This check does not prove those fields
   inside EZKL; wallet signature and service policy are separate evidence.

The service permit for later settlement should sign a domain-separated tuple
including `chainId`, verifying contract, permit nonce/deadline, ordered roots
of `(intentDigest, proofDigest, manifestDigest, verifiedSignal,
intentPolicyCheckDigest)`, plus the exact final `batchHash`/fills root. Each
user separately signs their exact final allocation. The contract verifies the
service EIP-712 permit and user signatures, nonce/deadline and transfer bounds;
it does **not** verify EZKL. The service is trusted to verify the proof, decode
the signal and make the intent comparison. A compromised permit signer/checker
can lie about that association, although it still cannot forge user allocation
signatures or exceed user-approved token allowances. This trust assumption
must be visible in the UI/report.

## Phase 1 design changes made

Updated `docs/sc6113/PHASE1_DESIGN.md`:

- Section 3 now distinguishes the current Provider metadata comparison from
  actual proof inputs and requires a separate signed-intent comparison.
- Section 1 reuse-map row now says the request/receipt/context fields are
  application-checked metadata and records that worker prove receives prices
  while worker verify checks the proof against the manifest bundle.
- Section 4 no longer describes `order_id`/witness commitment as circuit
  binding; it marks them application metadata and explains the check chain.
- Section 7 records the actual 20-input/5-output circuit, proof rebind result,
  separate proof and intent checks, and trusted service permit boundary.
- Section 11 C acceptance criteria now test proof output and application
  intent checks separately; provider metadata alone is not expected to reject
  a jointly rebound context.

## Phase 2B readiness

**Safe to proceed with Phase 2B object and signing-digest freeze**, provided the
schema has distinct fields for verified EZKL evidence, application
intent-policy check, user-signed intent/allocation, and service permit. Do not
name an application association as an EZKL-proven `intentHash`; use an explicit
`intentPolicyCheckDigest` or equivalent. Do not put a `verified=true` boolean
in the contract as proof evidence. Preserve the trust model: service signature
attests to off-chain verification; contract validates that service signature
and the users' exact authorizations, not the proof itself.
