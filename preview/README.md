# CipherMesh allocation preview

Open the built CipherMesh.html locally in Edge or Chrome. No service, RPC, account or wallet needed. The Chinese founder notes are in brief.html. Keep both files together.

From the repository root with Python 3.11+ and Node 22+, in PowerShell

```powershell
npm install --prefix preview --no-save --no-package-lock ethers@6.15.0 playwright-core
python preview/build.py preview/CipherMesh.html preview/node_modules/ethers
node preview/smoke.cjs preview/CipherMesh.html
node preview/verify.cjs "$HOME/Downloads/CipherMesh-signed.json"
```

The smoke test uses an installed Edge. Set CHANNEL to chrome for Chrome. The verifier returns 0 for unchanged candidates, 1 for a changed candidate and 2 for rejected input. It rebuilds the scenarios locally. It ignores the exported valid and recovered hints. The offline page signs only synthetic allocations. Anyone can generate a fresh set of keys and a consistent example. Successful verification establishes internal consistency only.

## Scope

The Python build imports match_batch and extracts the EIP-712 types and fill type string from the V2 implementation. The page looks up a precomputed result for each combination of 1–12 tBTC and two asks. All sample amounts fit exactly in JS safe integers. Do not extend these number operations to production token amounts.

The preview uses keccak256 of the compact JSON array containing the mode, ephemeral addresses and generated replay as batchHash, also used as the illustrative fill batch ID. This differs from the protocol BatchV2 digest. The domain uses a placeholder address, chain 31337 and approvals expire at timestamp zero. No actual intents, wallet approvals, privacy guarantees, EZKL proofs, verifier permits, chain transactions or real counterparties are represented. See the root README for the separate full runtime.
