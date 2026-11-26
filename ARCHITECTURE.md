# Architecture

## Phase 1 decisions

- Python is the system-of-record for orchestration and agent contracts.
- OpenAI Agents SDK is isolated behind application contracts; no provider-specific code belongs in domain logic.
- FastAPI exposes the future REST boundary.
- PostgreSQL is the planned durable store; SQLAlchemy/asyncpg are declared but no database connection is made in Phase 1.
- Next.js is reserved for the future web console; the frontend is intentionally not scaffolded until API contracts stabilize.
- REST, MCP, and webhooks enter through integration adapters, never directly through agents.
- Tenant identity is mandatory on task contracts and will be enforced again at persistence and authorization boundaries.

## Logical flow

`Client -> API -> Manager -> specialist agents -> Reviewer -> Reporting/API`

Every task carries tenant context, audit metadata, status, outputs, warnings, and source references. Human approval gates will be added before high-impact actions and exports.
