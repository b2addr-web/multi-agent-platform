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

For dependency auditing, synchronize all extras from the lock and run the strict `pip-audit` command in the README. For a local secret scan, use Gitleaks 8.30.1 with `git --redact --log-opts='--all' .` for history and `git --redact --staged .` for staged changes. These scans cover known advisories and recognizable secret patterns.
