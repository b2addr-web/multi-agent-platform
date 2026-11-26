# Contributor and agent guidance

- The current implementation scope is Phase 2A. External integrations, real-data workflows, public execution endpoints, and Phase 2B require explicit approval.
- Keep domain contracts provider-neutral. Put SDK, REST, MCP, and webhook details in adapters.
- Preserve tenant isolation in every new request, event, query, and test.
- Add or update tests with every behavior change; do not claim a test passed unless it was executed.
- Never commit `.env`, API keys, passwords, customer data, or generated credentials.
- Prefer small, typed, reviewable changes and document architectural decisions.
