# Runtime naming migration

The course phase records in this directory are retained as historical material.
Their former package, route, command and runtime paths describe the repository
at the time each phase was completed.

The active implementation now uses product naming. Current protocol, backend
and run instructions live in `docs/private-settlement/`, while the canonical
cross-language vector lives in `protocol/private-settlement/`. Earlier local
signatures, permits, batch hashes and deployment records are intentionally not
converted to the new EIP-712 identity.

## Protocol identity migration

| Historical value | Current product value |
| --- | --- |
| `CipherMeshSC6113` | `CipherMeshPrivateSettlement` |
| `SC6113_PAIR_V2` | `CIPHERMESH_PRIVATE_SETTLEMENT_PAIR_V2` |
| `SC6113_INTEGER_UNIFORM_V1` | `CIPHERMESH_PRIVATE_SETTLEMENT_INTEGER_UNIFORM_V1` |
| `SC6113_BATCH_ID_V2` | `CIPHERMESH_PRIVATE_SETTLEMENT_BATCH_ID_V2` |
| `SC6113_ALLOCATION_NONCE_V2` | `CIPHERMESH_PRIVATE_SETTLEMENT_ALLOCATION_NONCE_V2` |
| `SC6113_SERVICE_BUNDLE_V1` | `CIPHERMESH_PRIVATE_SETTLEMENT_SERVICE_BUNDLE_V1` |
| `SC6113_INTENT_POLICY_V1` | `CIPHERMESH_PRIVATE_SETTLEMENT_INTENT_POLICY_V1` |
| `SC6113_SIGNAL_DIRECTION_V1` | `CIPHERMESH_PRIVATE_SETTLEMENT_SIGNAL_DIRECTION_V1` |

The current vector is
`../../protocol/private-settlement/test-vectors-v2.json`. The current digest
harness is `contracts/src/PrivateSettlementDigestHarness.sol`. Historical
documents below intentionally preserve the names and commands that applied to
their original commits; use the product runbooks for executable instructions.
