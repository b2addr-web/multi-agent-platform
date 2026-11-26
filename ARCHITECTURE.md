# Architecture

## Phase 2A decisions

- Python is the system-of-record for orchestration and agent contracts.
- The optional OpenAI adapter implements the same intent interface as the Fake Provider. The manager maps a recognized intent to a server-owned plan. The current plan covers the weekly business report using the synthetic snapshot's week and fixed analysis scope.
- FastAPI exposes the future REST boundary.
- PostgreSQL is the planned durable store; SQLAlchemy/asyncpg are declared but no database connection is made in Phase 1.
- Next.js is reserved for the future web console; the frontend is intentionally not scaffolded until API contracts stabilize.
- REST, MCP, and webhooks enter through integration adapters, never directly through agents.
- The runtime registry maps agent IDs to planners or workers. New trusted workers and plans can be registered without scheduler changes. Workers receive only their scoped request and the declared dependencies' results.
- The engine verifies immutable tenant and task IDs plus the registered agent ID before accepting a worker result.
- Automatic retries handle explicit transient failures and timeouts. Bounded review corrections rerun the draft and reviewer while reusing upstream results. An approval gate pauses the run and retains completed results. These checkpoints, idempotency keys and audit events live in one process and are lost at process restart.

## Logical flow

```mermaid
flowchart LR
    Request --> Manager
    Manager --> Data
    Data --> Sales & Finance & Marketing
    Sales & Finance & Marketing --> Draft
    Data --> Reviewer
    Draft --> Reviewer
    Reviewer -->|Verified| Report
    Reviewer -->|Bounded correction| Draft
    Reviewer -->|Limit exhausted| Failed
```

An optional human gate precedes draft generation. It authorizes the step, including bounded corrections. Independent steps run in bounded batches on one event loop. The overall deadline includes time spent waiting for approval. FastAPI retains its foundational read-only surface.

The reviewer reloads the tenant's authoritative synthetic row, verifies provenance and report shape, checks period and currency, and reconciles integer halala amounts. Audit events contain trusted identifiers, step status, duration, fixed error/finding codes, and token/cost counters.
