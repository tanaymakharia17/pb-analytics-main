---
name: Auth, RBAC, Governance
description: Who can log in, what they can do, and how catalog changes are controlled.
type: plan
status: draft
---

# 10 — Auth, RBAC, Governance

## Authentication

- **Provider.** Google Workspace SSO only.
- **Domain lock.** `@pagarbook` (and `@pagarbook.com.bd` if that exists — confirm in open questions).
- **No local accounts.** No password resets. No email/password forms.
- **Session.** NextAuth cookie, 12h expiry, sliding refresh.
- **JWT.** Derived from session for calls into the query API.
- **Logout.** Revokes session on both Next.js and query API side.

Failure modes:
- User from a non-allowed domain → 403 with a friendly "ask IT to add you" message.
- Session expired → redirect to login.
- Google down → degraded login only; already-authenticated users keep working until their session expires.

## Authorization — roles

Three roles. Assigned in Postgres (`users.role`).

### Viewer (default)
- Read every panel.
- Read the entire catalog.
- Read their own saved views + any shared views.
- Create / update / delete their own saved views.

Assigned automatically on first login via SSO. Everyone at PagarBook starts here.

### Owner
- Everything a Viewer can do.
- Edit catalog entries where their `team_id` matches the event's `owner_team_id`.
- Create new catalog entries for their team.
- Deprecate events their team owns.
- Cannot edit other teams' events.

Assigned manually by an admin. Limited to tech leads and designated owners.

### Admin
- Everything.
- Edit any catalog entry.
- Manage teams (create, rename, delete).
- Promote / demote users between roles.
- Rotate app tokens used by ingest.
- Read the audit log.

Assigned to the platform team that owns this tool. Target: ≤5 admins.

## Authorization — what v1 does not do

- No per-panel RBAC. Any staff member can see every panel.
- No data-level RBAC. Country filters are user preference, not access control.
- No time-limited / just-in-time admin access. Admins are admins.
- No delegation workflows ("let X edit this event for the next hour").
- No SCIM or auto-provisioning. Role elevation is manual.

These are fine omissions for v1 on an internal tool. Flag them if the security team disagrees.

## Governance — catalog

The catalog is a contract between the tool and its users: if the tool says an event exists, that event is real, owned, and understood.

### Rules

1. **Every active event has an owner.** Promoting from `planned` → `active` requires `owner_team_id` set.
2. **Every active event has a description.** Empty descriptions are rejected at registration.
3. **Every active event has a sample payload.** Makes the detail drawer useful.
4. **Schema changes are versioned.** New version appended, old version stays valid until its TTL for in-flight events.
5. **Deprecation is a process.** Mark `status = deprecated`, owner announces in their Slack channel, 30-day grace window, then status becomes `archived`. Never delete catalog rows — we need them for historical queries.
6. **Audit everything.** Every catalog mutation writes an `audit_log` row with before/after.
7. **Seed via PR, not UI.** In v1, catalog entries are added by merging into the seed repo. A migration loads them into Postgres on deploy. UI edit comes post-GA (FR-16).

### Ownership of ownership

The platform team owns the catalog tooling. Engineering teams own the entries. Ambiguity ("which team owns `notifications.push_opened`?") is resolved by the platform team in a weekly sync during the first month post-launch.

## Governance — tokens and secrets

- **App tokens** (for ingest) live in Postgres, hashed. Rotated quarterly. Rotation is staged (dual-valid window of 72h).
- **Secrets** (JWT signing keys, DB creds, Google OAuth secret) live in AWS Secrets Manager / Vault. Never in repo, never in env files committed.
- **CI/CD** reads secrets via OIDC → short-lived credentials. No long-lived service accounts in GitHub Actions.

## Audit log contents

Every row captures:
- `actor_user_id` — who did it
- `action` — enum: `catalog.create`, `catalog.update`, `catalog.deprecate`, `team.create`, `role.assign`, `token.rotate`, `saved_view.share`, `saved_view.unshare`, etc.
- `entity` + `entity_id`
- `before` + `after` — JSON diffs
- `at` — timestamp

Admin-only UI in v1. Exportable to CSV for compliance asks.

## Incident playbook (auth specifically)

- **Suspected leaked app token.** Admin rotates, observes ingest reject rate, invalidates the old token at the 72h mark.
- **Suspected leaked session.** Admin invalidates the user's session. User re-authenticates via Google.
- **Admin off-boarded.** IT removes from the allowed domain → next session validation kicks them out.
