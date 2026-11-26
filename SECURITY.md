# Security baseline

- Secrets are environment-managed and excluded by `.gitignore`; `.env.example` contains placeholders only.
- Tenant IDs are required in the shared task contract. Future database queries must include tenant predicates and database-level protections where supported.
- External integrations must use least-privilege credentials, explicit adapter interfaces, timeouts, retries with limits, and signed webhooks.
- Audit events must record actor, tenant, action, target, outcome, and correlation ID without storing secrets or unnecessary personal data.
- Reviewer and human approval gates are required for high-impact financial, customer, or write operations.
- Dependencies must be pinned or bounded, reviewed for license/security posture, and updated through CI.

Known Phase 1 limitations: no authentication, authorization middleware, encryption-at-rest configuration, secret vault, database, or external connector is active yet.
