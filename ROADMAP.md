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

## Local-first foundation

- [x] CLI, JSON example, and offline default runtime
- [x] Optional Docker recipe and CI build check
- [x] Bilingual quickstart, license proposal, and MCP transport compatibility research
- [ ] Approve the license, validate distribution notices, and authorize publication separately

## MCP server (Phase 3)

- Local stdio, nine read-only tools, explicit configured snapshots, and official SDK integration tests
- Local Codex discovery verified; desktop client interoperability and Linux CI verification remain open
- Optional Streamable HTTP after authenticated, scoped remote operation and isolation are verified

## Local data, persistence, and model integrations

- [x] Read-only Excel, CSV, JSON, REST, SQLite, PostgreSQL, and external MCP connectors with quality checks and lineage
- [ ] Exercise PostgreSQL against a provisioned local instance and test approved external HTTPS endpoints
- [ ] Signed webhook adapters
- Add SQLite when durable state is needed and preserve PostgreSQL as an optional backend
- [x] Optional Ollama, OpenAI, Anthropic, Gemini, and compatible model transports with schema and budget checks
- [ ] Live cloud verification using user-owned accounts only when explicitly approved
- [ ] Broader local model, workload, and platform interoperability checks
- Preserve the former Phase 2B's persistence, permissions and restart-recovery work as requirements for the applicable local or shared deployment

Hosted UI, billing, and subscriptions are retired product requirements.

## ملخص خارطة الطريق

اكتمل أساس التشغيل المحلي وخادم MCP عبر `stdio`. تظل اختبارات بقية العملاء وGitHub CI مفتوحة. تلي هذه المرحلة بعد المراجعة موصلات البيانات، والتخزين المحلي عند الحاجة، ومحوّلات النماذج المحلية والخارجية. نشر المشروع واعتماد الرخصة قراران منفصلان.
