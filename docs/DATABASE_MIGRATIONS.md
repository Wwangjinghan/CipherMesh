# Database migrations

Revision `0001_initial` includes every current ORM table from Layer 2,
processed intents, settlement/outbox execution, Agent Protocol and Dynamic
Runtime/HITL/checkpoint storage.

The current head is `0005_private_negotiation`. Revision `0003_p1a_signed`
contains signed-approval/key-binding records; `0004` adds the independent
on-chain settlement job, attempt, and receipt tables without changing the
existing residual `execution_jobs` semantics. Revision `0005` adds the
public-only private-negotiation Agreement and residual state without storing
complete private mandates.

Create a new database:

```powershell
alembic -x database_url=sqlite+aiosqlite:///./new.db upgrade head
alembic -x database_url=sqlite+aiosqlite:///./new.db current
alembic history
```

Development and tests may use controlled `Base.metadata.create_all`.
`APP_ENV=production` never does so and fails unless the database contains all
tables and the Alembic version equals the application head.

## Existing local database

1. Stop all processes and make a recoverable copy.
2. Inspect tables, indexes, unique constraints and application version.
3. If the schema exactly equals `0001_initial`, `alembic stamp 0001_initial`
   may be appropriate.
4. Otherwise produce and review a forward migration on a copy.
5. Never stamp an unknown schema merely to silence startup checks.

Downgrade tests are restricted to disposable databases. CipherMesh does not
modify, replace or delete an existing `ledger.db` during tests or Demo cleanup.
