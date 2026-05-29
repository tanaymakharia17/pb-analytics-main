---
name: Open Questions
description: Decisions still outstanding. Each has an owner, a phase-by date, and a default if nothing is decided.
type: plan
status: draft
---

# 19 — Open Questions

Every `??` in the other docs points back here. Each question has:
- **Why it matters** — what it unblocks.
- **Decide by** — the phase this must be resolved in.
- **Default** — what the plan assumes if no answer arrives.
- **Owner** — who to chase (placeholder now; assign later).

## Scope and product

### Q1. Is the catalog owned 1:1 by existing PagarBook engineering teams?
- **Why it matters.** Ownership is a hard requirement for catalog governance (NFR-7, FR-1).
- **Decide by.** Phase 2 (catalog seeding).
- **Default.** Map events → existing teams using best-guess; platform team resolves conflicts in a weekly sync.
- **Owner.** Platform team + eng leads.

### Q2. What are the actual event volumes today (IN vs BD, peak vs average)?
- **Why it matters.** Drives ClickHouse sizing, Kafka partition count, and whether NFR-2 (20k/s) has enough headroom.
- **Decide by.** Phase 1.
- **Default.** Plan assumes peak ~20k/s, 3× headroom. Revisit in Phase 1 load test.
- **Owner.** Data team or whoever owns existing instrumentation.

### Q3. Is there an existing tracking stack (Firebase, Mixpanel, in-house) we are migrating off, or is this net-new?
- **Why it matters.** Determines whether we need a dual-write migration phase, and whether SDKs need to be built or adapted.
- **Decide by.** Phase 1.
- **Default.** Assume a thin adapter in existing apps points at the new endpoint; no parallel migration.
- **Owner.** Mobile leads + backend leads.

### Q4. Who are the 5 design-partner PMs?
- **Why it matters.** Phase 3 exit criteria depends on their engagement.
- **Decide by.** Start of Phase 3.
- **Default.** Platform team picks one PM per domain (attendance, payroll, reimbursement, geo, onboarding) via PM lead.
- **Owner.** PM leadership + platform lead.

## Architecture

### Q5. Redpanda vs Kafka (MSK) for the queue.
- **Why it matters.** Biggest operational choice after ClickHouse.
- **Decide by.** Phase 0 (before infra provisioning).
- **Default.** Redpanda for simpler ops and Kafka protocol compat.
- **Owner.** Platform team.

### Q6. Go vs TypeScript for backend services.
- **Why it matters.** Determines hiring signal, shared tooling, type reuse.
- **Decide by.** Phase 0 (before scaffolding).
- **Default.** Go for ingest/writer (ops-friendly single binary), TypeScript for query API (shares types with frontend via OpenAPI).
- **Owner.** Backend lead.

### Q7. ClickHouse self-hosted vs ClickHouse Cloud.
- **Why it matters.** Cost vs ops tradeoff. Self-hosted is cheaper at scale but requires on-call muscle.
- **Decide by.** Phase 0.
- **Default.** Self-hosted single node in staging, promote to ClickHouse Cloud if ops burden exceeds plan-team capacity.
- **Owner.** Platform team.

### Q8. Hosting / cloud provider.
- **Why it matters.** Determines Terraform modules, IAM model, VPN access, DNS.
- **Decide by.** Phase 0.
- **Default.** Match whatever PagarBook already uses for backend services.
- **Owner.** Infra / SRE.

### Q9. Managed Postgres vs self-hosted.
- **Why it matters.** Reliability of the catalog + auth path.
- **Decide by.** Phase 0.
- **Default.** Managed (RDS / Cloud SQL).
- **Owner.** Platform team.

### Q10. Is "greenfield, own the stack" meant literally (write our own columnar store)?
- **Why it matters.** Biggest scope risk in the entire plan.
- **Decide by.** Immediately.
- **Default.** We build the app (ingest, writer, query API, frontend) and self-host OSS infra (ClickHouse, Redpanda, Postgres). We do not write our own storage engine.
- **Owner.** You (the user / reviewer).

## Data and privacy

### Q11. Are any user identifiers regulated in IN / BD the way they would be under GDPR?
- **Why it matters.** PII policy, consent capture, data residency.
- **Decide by.** Phase 2.
- **Default.** Treat everything as if regulated: hash user_id at the SDK, no raw PII in properties, schema registry rejects PII-shaped fields.
- **Owner.** Legal / compliance.

### Q12. Must IN data stay in IN? Must BD data stay in BD?
- **Why it matters.** Single-region vs multi-region architecture.
- **Decide by.** Phase 0 (before choosing regions).
- **Default.** Single region that best serves both countries until legal clarifies.
- **Owner.** Legal / compliance + infra.

### Q13. Retention: 13 months or 24 months?
- **Why it matters.** ClickHouse disk sizing and cost.
- **Decide by.** Phase 0 (sizing) / Phase 1 (TTL).
- **Default.** 13 months per plan.
- **Owner.** PM + platform lead.

## Org

### Q14. Who owns this platform long-term?
- **Why it matters.** On-call, feature work after GA, budget ownership.
- **Decide by.** Before Phase 5 launch.
- **Default.** The platform team that builds it. Backfilling other work is a separate org conversation.
- **Owner.** Engineering leadership.

### Q15. Infra budget / month.
- **Why it matters.** ClickHouse sizing, retention, choice of managed vs self-hosted.
- **Decide by.** Phase 0.
- **Default.** Rough-order estimate: $2–5k/month at current PagarBook scale for the full stack (ClickHouse + Redpanda + Postgres + Redis + K8s). Confirm with finance.
- **Owner.** Platform lead + finance.

## Ongoing

### Q16. Unknown-event handling: first-class feature or deferred?
- **Why it matters.** Ingest API complexity in Phase 1.
- **Decide by.** Phase 1.
- **Default.** Stubbed in Phase 1 behind a flag; real feature in Phase 2+ if engineers ask for it.
- **Owner.** Platform team.

### Q17. Rate limiting per app token?
- **Why it matters.** Protection against a misbehaving client flooding ingest.
- **Decide by.** Phase 1.
- **Default.** Trust clients in v1; revisit if we see abuse.
- **Owner.** Platform team.

### Q18. How do non-engineers edit the catalog (FR-16)?
- **Why it matters.** Biggest post-GA UX question.
- **Decide by.** Post-GA planning.
- **Default.** v1 is read-only for non-admins; catalog edits flow through eng PRs.
- **Owner.** PM + platform team.

---

## How this file is maintained

- Every open question should either get answered (update the plan doc that referenced it, then strike through here) or be re-scoped.
- Before each phase starts, the plan owner walks this file and confirms no `decide by` dates are overdue.
- New questions discovered mid-phase get added here with a `decide by` phase.
