# Security baseline

- Secrets are environment-managed and excluded by `.gitignore`; `.env.example` contains placeholders only.
- The internal engine takes a trusted `Principal` from its composition root. It checks tenant and actor on submission, reads, advancement, and cancellation, checks tenant and approval permission for decisions, and validates each returned task ID, tenant, and agent.
- Worker code and the registry are trusted and read-only in the demo. The model classifies intent using an allowlisted outcome. Model output cannot define steps, privileges, commands, or tools. Synthetic dataset rows stay inside deterministic workers. The optional adapter requires explicit configuration, passes only objective text, and disables SDK tracing. Keep provider debug logging disabled when evaluating that adapter.
- Execution has task, parallelism, attempt, correction, deadline, and model budgets. The optional provider preflights its estimated costs and the engine checks reported usage before dispatch. Provider framing and billing remain estimates, and timed-out requests may incur unreported usage.
- External integrations must use least-privilege credentials, explicit adapter interfaces, timeouts, retries with limits, and signed webhooks.
- Audit events must record actor, tenant, action, target, outcome, and correlation ID without storing secrets or unnecessary personal data.
- Reviewer and human approval gates are required for high-impact financial, customer, or write operations.
- Dependencies must be pinned or bounded, reviewed for license/security posture, and updated through CI.

The in-process tenant checks depend on the trusted composition root and trusted workers. Authentication, tenant membership, RBAC, PostgreSQL row isolation, durable idempotency and retention, and worker sandboxing remain future work. The execution engine has no HTTP routes.

The local CLI runs with the invoking account's OS permissions and reads only the explicitly supplied regular JSON file. The Docker recipe runs as a non-root user. Mount selected input files read-only and limit access to any redirected report output. The reviewer checks consistency against the supplied snapshot. Treat custom input and any output shared with an MCP client as potentially sensitive.

The MCP server uses local stdio only and binds no socket. The operator selects up to 16 regular JSON files of up to 64 KiB under a trusted source directory. Startup rejects traversal, symlinks/reparse points within the source tree, and multiply-linked files. Windows checks the final opened handle. POSIX walks directory descriptors with no-follow opens. Analysis tools accept scoped IDs and structured report values. Run separate processes and roots for clients with different data access. Keep source directories under trusted OS permissions.

Report publication is opt-in through an operator-selected directory, with generated file names and atomically exclusive creation. POSIX opens a chain of no-follow directory descriptors. Windows holds directory handles to guard against path swaps and rejects reparse points. Clients cannot pass a destination, request an overwrite, or submit document content. Files are capped at 4 MiB and reopened before publication. Output checks cover formula cells, external relationships, macros, active PDF content and fixed author metadata. Documents contain reviewed aggregates and configured source IDs. Use a private, access-controlled local output directory, and choose source IDs suitable for sharing.

Model calls are disabled by default. The process owner can opt into model-assisted reports with a startup config. Cloud mode requires explicit aggregate-sharing consent and a separate vendor key; Ollama targets an IP loopback address. The model receives scoped aggregates and allowlisted decision labels, and its output passes schema and code checks. Tool arguments cannot supply credentials, model endpoints, prompts, or filesystem paths. Secrets and provider response bodies are kept out of application logs.

The hub accepts only configured source IDs and paths. It caps inputs at 4 MiB per file, 512 KiB per network response, 1,000 rows and 32 columns per source. It preflights XLSX archives and XML and refuses formulas and external/active content. SQLite reads an in-memory snapshot with query-only and authorizer checks. PostgreSQL uses a loopback connection, a read-only transaction, fixed SELECT statements, and a limited role. REST and outbound MCP enforce an exact URL and configured IP origin with redirects and environment proxies disabled. External MCP read-only hints require operator trust. Diagnostics never include record values or credentials.

The server caps concurrent tool execution at four calls and uses a five-second default call limit. Opt-in AI runs use their configured model and run deadlines. Application failures use fixed codes and logs go to stderr. SDK-level protocol behavior is distinct from application validation. Review a client's cloud and sharing policies before making local data available through it.

The report server admits one renderer at a time. A canceled request keeps that slot until the render thread exits and cannot publish its output. Concurrent exports can return `report_export_busy`. Model transports require identity-encoded responses and cap raw bytes before parsing.

Power BI uses the startup operator's approved input and output roots. CSV values
are validated and embedded as data. DAX and Power Query are generated from fixed
templates, and the service has no tool for executing supplied expressions.
Generated projects contain the source snapshot and must be treated accordingly.
A canceled Power BI request retains its compute slot until the background work
finishes and cannot publish from that task. A second compute request receives
`powerbi_worker_busy`.

The stdio server limits each input frame to 65,536 Unicode characters, including its line terminator. Over-limit input closes the read side of the session with a fixed diagnostic. The local host remains trusted to launch the process and manage the datasets and output directory.

## Reporting vulnerabilities | الإبلاغ عن الثغرات

Contact the maintainer privately and include a minimal reproduction with synthetic data. Share impact and affected versions. Keep credentials and real records out of the report. A public release should enable a private security reporting channel before accepting reports.

أبلغ المشرف عبر قناة خاصة، وأرفق خطوات إعادة الإنتاج ببيانات اصطناعية والإصدار المتأثر. تجنّب إرسال بيانات فعلية أو أسرار.

For dependency auditing, synchronize all extras from the lock and run the strict `pip-audit` command in the README. For a local secret scan, use Gitleaks 8.30.1 with `git --redact --log-opts='--all' .` for history and `git --redact --staged .` for staged changes. These scans cover known advisories and recognizable secret patterns.
