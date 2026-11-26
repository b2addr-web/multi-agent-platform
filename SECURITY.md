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

The MCP server uses local stdio only and binds no socket. The operator selects up to 16 regular JSON files of up to 64 KiB, under a trusted source directory. Startup rejects traversal, symlinks/reparse points within the source tree, and multiply-linked files. Windows checks the final opened handle; POSIX walks directory descriptors with no-follow opens. Tools only receive source IDs and structured report values. They perform no writes, shell execution, arbitrary reads, or model calls. A local client can see values from the configured sources; run separate processes and roots when separate clients need different data. Keep source directories under trusted OS permissions. The stdio host remains trusted at the transport level.

The server caps concurrent tool execution at four calls and uses a five-second call limit with shorter workflow and worker timeouts. Application failures use fixed codes and logs go to stderr. SDK-level protocol behavior is distinct from application validation. Review a client's cloud and sharing policies before making local data available through it.

## Reporting vulnerabilities | الإبلاغ عن الثغرات

Contact the maintainer privately and include a minimal reproduction with synthetic data. Share impact and affected versions. Keep credentials and real records out of the report. A public release should enable a private security reporting channel before accepting reports.

أبلغ المشرف عبر قناة خاصة، وأرفق خطوات إعادة الإنتاج ببيانات اصطناعية والإصدار المتأثر. تجنّب إرسال بيانات فعلية أو أسرار.

For dependency auditing, synchronize all extras from the lock and run the strict `pip-audit` command in the README. For a local secret scan, use Gitleaks 8.30.1 with `git --redact --log-opts='--all' .` for history and `git --redact --staged .` for staged changes. These scans cover known advisories and recognizable secret patterns.
