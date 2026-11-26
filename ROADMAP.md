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

## MCP server (next, after review)

- Local stdio, read-only tools, explicit configured data sources, and interoperability tests
- Optional Streamable HTTP after authenticated, scoped remote operation and isolation are verified

## Local data, persistence, and model integrations

- Expand JSON support and add CSV, Excel, REST API, MCP client, SQL database, and signed webhook adapters
- Add SQLite when durable state is needed and preserve PostgreSQL as an optional backend
- Add Ollama and other local models, plus optional Anthropic, Gemini, and OpenAI with user-supplied keys
- Preserve the former Phase 2B's persistence, permissions and restart-recovery work as requirements for the applicable local or shared deployment

Hosted UI, billing, and subscriptions are retired product requirements.

## ملخص خارطة الطريق

اكتمل أساس التشغيل المحلي عبر CLI ومثال JSON، وأُضيف تعريف Docker اختياري. تبدأ المرحلة التالية بعد المراجعة بخادم MCP محلي للقراءة، مع اختبارات توافق العملاء. تليها موصلات البيانات، والتخزين المحلي عند الحاجة، ومحوّلات النماذج المحلية والخارجية. نشر المشروع واعتماد الرخصة قراران منفصلان.
