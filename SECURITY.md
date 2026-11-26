# Security baseline

- Secrets are environment-managed and excluded by `.gitignore`; `.env.example` contains placeholders only.
- Task models require a nonblank tenant ID. The result scope check verifies both tenant and task IDs supplied by the caller. Authentication, tenant membership, storage isolation, and enforcement at HTTP and worker boundaries are pending.
- External integrations must use least-privilege credentials, explicit adapter interfaces, timeouts, retries with limits, and signed webhooks.
- Audit events must record actor, tenant, action, target, outcome, and correlation ID without storing secrets or unnecessary personal data.
- Reviewer and human approval gates are required for high-impact financial, customer, or write operations.
- Dependencies must be pinned or bounded, reviewed for license/security posture, and updated through CI.

Known Phase 1 limitations: no authentication, authorization middleware, encryption-at-rest configuration, secret vault, database, or external connector is active yet.

For dependency auditing, synchronize all extras from the lock and run the strict `pip-audit` command in the README. For a local secret scan, use Gitleaks 8.30.1 with `git --redact --log-opts='--all' .` for history and `git --redact --staged .` for staged changes. These scans cover known advisories and recognizable secret patterns.
