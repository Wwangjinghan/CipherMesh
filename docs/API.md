# API

Start with `python -m src.cli --profile demo-offline api`.

## Health

- `GET /health/live` — process liveness only.
- `GET /health/ready` — required database, schema, proof, operator, Artifact,
  RAG and Router boundaries.
- `GET /health/components` — sanitised component status.

## Operator task API

- `GET/POST /agent/tasks`
- `GET /agent/tasks/{task_id}`
- `GET /agent/tasks/{task_id}/events`
- `GET /agent/tasks/{task_id}/approval`
- `POST /agent/tasks/{task_id}/approval`
- `POST /agent/tasks/{task_id}/cancel`
- `POST /agent/tasks/{task_id}/resume`
- `GET /api/tasks/{task_id}/detail`
- `GET /api/overview`, `/api/evaluation`, `/api/zk/limitations`

Development/test allows the configured test operator. Production-guarded
requires `Authorization: Bearer ...`; it is a narrow boundary, not OAuth.
Trace, Artifact summary and approval routes share the same operator dependency.

Errors use:

```json
{
  "error_code": "APPROVAL_VERSION_CONFLICT",
  "message": "safe summary",
  "trace_id": "request correlation id",
  "retryable": false,
  "details": {}
}
```

Raw traceback, API keys, operator tokens, Witness plaintext, proof body, private
paths and complete risk policy are not returned. OpenAPI describes a simulated
system; all side effects remain backend-validated.
