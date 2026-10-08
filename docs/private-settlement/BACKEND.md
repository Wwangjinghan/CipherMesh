# Private Settlement Backend

The product backend is the Flask package `src.private_settlement_api`. It owns
proposal preparation, wallet signature validation, deterministic matching,
permit signing, lifecycle persistence and V2 event indexing. Core protocol
types and hashing live in `src.private_settlement`.

Start the local service after loading generated runtime configuration:

```powershell
. .runtime/private-settlement/local-api.ps1
python -m src.private_settlement_api
```

The HTTP prefix is `/api/private-settlements`. Principal resources are config,
intent typed data, batch preparation/status, personal allocation packages,
allocation signature/decline, immutable settlement calldata, wallet transaction
tracking, index synchronization and owner history.

The frontend consumes these resources from the core
`/private-negotiation` workspace. The older bilateral negotiation session view
is retained under `/private-negotiation/<session-id>` for existing records, but
it is not a second product entry or a substitute for the V2 settlement flow.

EZKL continues to run through the existing isolated worker subprocess. Proof
bytes are not treated as application intent bindings. The service private key
signs only `BatchPermitV2`; it must differ from an optional operator key. The
operator relay is disabled by default, and the service never signs a user's
intent or allocation.

SQLite defaults to
`.runtime/private-settlement/private-settlement.sqlite3`. Tables use the
`private_settlement_` prefix. Earlier local databases are ignored: signed
payloads under the previous protocol identity are not migrated or rewritten.

The Flask server defaults to loopback. The proof upload, permit issuance and
operator endpoints have no public authentication layer and must not be exposed
directly to the Internet.
