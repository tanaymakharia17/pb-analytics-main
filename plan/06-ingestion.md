---
name: Ingestion
description: How events move from a client or server into ClickHouse.
type: plan
status: draft
---

# 06 — Ingestion

## Flow

```
client/server  ──POST /v1/ingest──▶  Ingest API ──▶  events.raw ──▶  Writer ──▶  ClickHouse
                                         │                            │
                                         │                            ├──▶  events.dlq (validation fail)
                                         │                            └──▶  Schema registry (Postgres)
                                         │
                                         └──▶  App token DB (Postgres)
```

## `POST /v1/ingest`

Accepts a batch of up to 100 events per request.

### Request
```http
POST /v1/ingest
Authorization: Bearer <app_token>
Content-Type: application/json

{
  "events": [
    {
      "event_id": "...",
      "event_name": "reimbursement.tab_opened",
      "timestamp": "2026-04-13T10:00:00.000Z",
      "user_id": "hash_abc",
      "session_id": "sess_123",
      "country": "IN",
      "source": "android",
      "app_version": "4.12.0",
      "properties": { "entry_point": "home_tile" }
    }
  ]
}
```

### Response
```json
{ "accepted": 1, "rejected": 0, "errors": [] }
```

HTTP 202 for accepted (enqueued; not yet in ClickHouse). HTTP 400 on envelope errors. HTTP 401 on bad token. HTTP 503 when Redpanda is unavailable (signals client to back off and retry).

## Ingest API responsibilities

1. **Auth** — hash Bearer token, look up in `app_tokens`. Cache result in-process for 60s.
2. **Envelope validation** — required fields present, `timestamp` within ±24h of `now()`, `event_name` matches regex, batch size ≤ 100.
3. **Known-event check** — is `event_name` in the active catalog?
   - `server` source: strict — unknown events rejected with 400.
   - `client` source: lenient — unknown events accepted but routed to a separate `events.unknown` topic with sampling (1% for high-volume discovery, 100% for low-volume). Engineers can see what clients are sending that we haven't catalogued yet.
4. **Enrichment** — set `received_at`, set `ingest_node`, fallback `country` from IP geo if missing.
5. **Enqueue** — produce to `events.raw`, partition key = hash(event_name). Use idempotent producer config.
6. **Acknowledge** — return 202 with per-event accept/reject list.

Ingest API does **not** validate `properties` against the schema. That happens in the writer, closer to where the schema registry lives, so ingest stays hot and stateless.

## Writer responsibilities

1. **Consume** `events.raw` with a consumer group.
2. **Fetch schema** for each event_name + version (cached 30s).
3. **Validate `properties`** against JSON schema.
   - Server events: validation failure → DLQ + metric + (later) alert.
   - Client events: validation failure → accept anyway, flag in a `schema_mismatch` counter, sample to DLQ at 1% for visibility.
4. **Batch** — accumulate rows, flush at 5k rows or 5s.
5. **Insert** into ClickHouse via `INSERT ... VALUES` with `async_insert=1` for better throughput.
6. **Commit Kafka offset** only after successful ClickHouse insert.
7. **Metrics** — batch size, flush latency, insert latency, rows/s, DLQ rate, per-event-name mismatch rate.

Writer is the one place that is allowed to block on ClickHouse. If ClickHouse is down, Redpanda holds data until the retention limit (7 days).

## Backpressure and failure

- **ClickHouse down.** Writer stops committing. Redpanda builds lag. Alert fires at 2 min lag. Ingest is unaffected.
- **Redpanda down.** Ingest returns 503. Clients back off. This is a visible outage and should alert the platform team immediately.
- **Writer down.** Consumer group rebalances. Ingest is unaffected.
- **Ingest down.** Clients back off. This is the most visible outage (events are lost if clients don't buffer locally). SDKs should buffer up to 5 min locally and retry.

## SDK notes (v1 scope is thin)

We don't ship net-new SDKs in v1 — PagarBook's existing tracking code is expected to emit to the new endpoint with an adapter. `?? Existing tracking layer — see open questions.` Still, it's worth writing down the contract:

- **Android / iOS.** Local buffer (5 min or 100 events), flush on foreground/background, batched POST.
- **Web.** `navigator.sendBeacon` on unload, batched POST otherwise.
- **Server (Go / Node).** In-memory channel, 1s flush, at-least-once semantics.

All of them must: set `event_id` client-side (for dedupe), include `timestamp`, use the platform's app token.

## Replay tooling

A CLI (`writer-replay`) that:
- Reads a Kafka offset range from `events.raw`.
- Rewrites into a staging ClickHouse table.
- On success: swaps partitions into production.

Needed for:
- Deploying a new schema version and backfilling.
- Recovering from a bad writer deploy.
- Reprocessing after a DLQ triage.

## Open questions for this doc

- `??` Do existing PagarBook apps already emit events somewhere we can tee off, or is this a parallel migration with a dual-write phase?
- `??` Do we need a rate-limit per app token, or is trust-the-clients acceptable for an internal analytics pipe?
- `??` Should `events.unknown` be a real feature or deferred until we see unknowns in practice?
