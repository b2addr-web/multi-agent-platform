# Roadmap

## Phase 1 and 1.1 — Foundation

- [x] Contracts for seven agents and tenant-scoped tasks
- [x] Integration boundary protocols
- [x] FastAPI health endpoint
- [x] Synthetic fixture and CI
- [x] Security and architecture documentation

## Phase 2A — Internal orchestration

- [x] Manager, extensible registry, validated DAG and bounded execution
- [x] Fake Provider, optional OpenAI adapter, and independent deterministic reviewer
- [x] Local approvals, retries, cancellation, idempotency, and audit counters
- [x] Two-tenant synthetic demonstration and local regression tests
- [ ] Verify CI on an authorized private GitHub repository

## Phase 2B — Durable and authenticated runtime (requires approval)

- PostgreSQL migrations, persisted workflows and audit events, and restart recovery
- Authentication, RBAC, tenant membership, storage isolation, and cross-tenant tests
- Distributed coordination, resource quotas, and operational telemetry

## Phase 3 — Integration hub (requires approval)

- Versioned REST/MCP/webhook adapter SDK
- Credential vault integration and customer-specific connectors
- Scheduling and webhook ingestion

## Phase 4 — Product surface (requires approval)

- Next.js bilingual console, reporting exports, admin controls, and deployment hardening
