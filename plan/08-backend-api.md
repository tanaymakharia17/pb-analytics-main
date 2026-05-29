---
name: Backend API
description: The HTTP surface the frontend calls. Endpoints, auth, contracts, and versioning.
type: plan
status: draft
---

# 08 — Backend API

One service, JSON REST, OpenAPI-specced. No GraphQL in v1 — not worth the machinery for an internal tool.

## Conventions

- Base path: `/api/v1`
- JSON in, JSON out. `snake_case` in payloads.
- Errors: `{ "error": { "code": "...", "message": "...", "details": {...} } }`, HTTP status matches semantics.
- Auth: `Authorization: Bearer <jwt>` on every endpoint. JWT is the session token from the Next.js app.
- OpenAPI spec is the contract. Frontend generates its typed client from it.

## Endpoint list (v1)

### Auth / session
- `GET /me` — current user, permissions, role, team.

### Catalog
- `GET /events` — list. Query params: `q`, `team`, `tag`, `source`, `status`, `limit`, `offset`.
- `GET /events/:name` — detail: catalog entry, schema version, sample payload, owner team.
- `POST /events` — admin/owner only. Create or update. Body is catalog entry.
- `GET /teams` — list teams for filter dropdowns.

### Panels
- `GET /panels/overview` — params: `country`, `range`. Returns KPI object + top events array.
- `GET /panels/trend` — params: `country`, `range`, `event_names[]`, `grain`. Returns series array.
- `GET /panels/funnel` — params: `country`, `range`, `steps[]`, `window_days`. Returns per-step conversion + drop-off.
- `GET /panels/health` — (later phase) params: `country`, `range`.

### Saved views
- `GET /saved-views` — list views visible to current user (own + shared).
- `POST /saved-views` — create from current filter state.
- `PATCH /saved-views/:id` — rename, toggle shared.
- `DELETE /saved-views/:id` — owner or admin only.

### Audit log
- `GET /audit-log` — admin only. Paginated, filterable by actor / entity / action.

## Error taxonomy

| Code | HTTP | Meaning |
|---|---|---|
| `auth.unauthenticated` | 401 | Missing or invalid JWT. |
| `auth.forbidden` | 403 | Role doesn't allow this action. |
| `validation.bad_request` | 400 | Malformed params or body. |
| `not_found` | 404 | Entity doesn't exist. |
| `conflict` | 409 | E.g. saved view name collision. |
| `rate_limited` | 429 | Internal rate limit hit. |
| `upstream.clickhouse` | 503 | ClickHouse unavailable or timeout. |
| `upstream.postgres` | 503 | Catalog DB unavailable. |
| `internal` | 500 | Everything else. Logged with request ID. |

Every response includes `X-Request-Id` so support can correlate logs.

## Pagination

Cursor-based for lists that can grow (`/audit-log`). Offset-based for small lists (`/events`, `/teams`, `/saved-views`). Document which is which in the OpenAPI spec.

## Rate limiting

Per-user budget, generous (this is an internal tool with <500 users). 60 req/min per user. 429 on exceed. Headers: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`.

## Versioning

`/api/v1` is the only version in v1. When a breaking change is needed, we cut `/api/v2` and run them in parallel for 30 days. Non-breaking changes: additive only on `/v1`.

## Example: `GET /panels/overview`

### Request
```http
GET /api/v1/panels/overview?country=IN&range=30d
Authorization: Bearer <jwt>
```

### Response
```json
{
  "range": { "from": "2026-03-14", "to": "2026-04-13" },
  "country": "IN",
  "kpis": {
    "total_volume": 48239102,
    "distinct_events": 34,
    "avg_daily": 1607970,
    "server_volume": 31205432,
    "client_volume": 17033670
  },
  "top_events": [
    { "event_name": "attendance.checkin_submitted", "total": 8221033 },
    { "event_name": "reimbursement.tab_opened", "total": 4018122 }
  ],
  "generated_at": "2026-04-13T12:03:44Z",
  "cache_hit": true
}
```

## Cross-cutting middleware

1. **Request ID** — set if absent, echo in response.
2. **Structured logging** — one log line per request with request ID, user ID, path, status, latency, cache hit.
3. **Auth** — validate JWT, load user from Postgres (cached).
4. **RBAC** — policy-per-route, defined in a single file.
5. **Rate limit** — per-user sliding window.
6. **Metrics** — per-route counter + histogram.
7. **Timeout** — 5s for panel endpoints, 2s for catalog endpoints.

## OpenAPI spec lifecycle

- Spec lives in `api/openapi.yaml` in the repo.
- CI check: spec must match code (or code generated from spec — pick one in Phase 0).
- Frontend regenerates its typed client on every spec change.
- Breaking changes to the spec require a PR approval from the frontend owner.

## What we are not building

- GraphQL.
- gRPC.
- Webhooks outbound.
- File upload endpoints.
- Batch / bulk endpoints for the catalog.
- Admin API keys. Admins use SSO like everyone else.
