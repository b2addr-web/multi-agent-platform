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
- [x] Approve Apache 2.0 and add distribution notices
- [ ] Authorize public publication

## MCP server (Phase 3)

- Local stdio, nine read-only tools, explicit configured snapshots, and official SDK integration tests
- Local Codex discovery verified; desktop client interoperability and Linux CI verification remain open
- Optional Streamable HTTP after authenticated, scoped remote operation and isolation are verified

## Local data, persistence, and model integrations

- [x] Read-only Excel, CSV, JSON, REST, SQLite, PostgreSQL, and external MCP connectors with quality checks and lineage
- [x] Exercise PostgreSQL against a provisioned local instance with read and denial cases
- [ ] Test approved external HTTPS endpoints
- [ ] Signed webhook adapters
- Add SQLite when durable state is needed and preserve PostgreSQL as an optional backend
- [x] Optional Ollama, OpenAI, Anthropic, Gemini, and compatible model transports with schema and budget checks
- [ ] Live cloud verification using user-owned accounts only when explicitly approved
- [ ] Broader local model, workload, and platform interoperability checks
- Preserve the former Phase 2B's persistence, permissions and restart-recovery work as requirements for the applicable local or shared deployment

## Reviewed document generation (Phase 6)

- [x] Bilingual PDF, Excel, PowerPoint, Markdown and JSON exports from one approved run
- [x] Local CLI and opt-in stdio MCP publication, with post-render content checks
- [x] Synthetic examples from Excel, CSV and JSON
- [ ] Broader native viewer and operating system compatibility

Hosted UI, billing, and subscriptions are retired product requirements.

## Proposed v0.1.0

- [x] Local Windows and Linux quality gates, installation and documentation
- [x] Maintainer approval of Apache 2.0
- [ ] Maintainer authorization for public publication
- [ ] GitHub-hosted CI and native Office Arabic visual verification

[Release verification and compatibility limits](docs/RELEASE-QA.md)

## ملخص خارطة الطريق

اكتمل التشغيل المحلي وخادم MCP ومركز البيانات والتصدير بخمس صيغ واختبار PostgreSQL الحي. اعتُمدت رخصة Apache 2.0. يبقى النشر العام خاضعًا لموافقة صاحب المشروع، وكذلك التحقق من GitHub CI ومعاينة العربية في Microsoft Office.
