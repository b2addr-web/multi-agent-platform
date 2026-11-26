# Architecture

## Phase 1 decisions

- Python is the system-of-record for orchestration and agent contracts.
- The OpenAI Agents SDK is an optional dependency. Core contracts use Python and Pydantic and load without the SDK. A future adapter will implement the provider boundary.
- FastAPI exposes the future REST boundary.
- PostgreSQL is the planned durable store; SQLAlchemy/asyncpg are declared but no database connection is made in Phase 1.
- Next.js is reserved for the future web console; the frontend is intentionally not scaffolded until API contracts stabilize.
- REST, MCP, and webhooks enter through integration adapters, never directly through agents.
- Task requests and results carry immutable tenant and task IDs. A caller can use `TaskResult.validate_for` to reject mismatched results. The future orchestration layer must invoke the check before returning or persisting results.

## Logical flow

`Client -> API -> Manager -> specialist agents -> Reviewer -> Reporting/API`

Every task carries tenant context, audit metadata, status, outputs, warnings, and source references. Human approval gates will be added before high-impact actions and exports.
