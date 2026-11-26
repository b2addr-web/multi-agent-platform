# Contributor and agent guidance

- The current scope includes local CLI, stdio MCP, opt-in model assistance, and the read-only data hub. Public distribution, remote execution endpoints, and subsequent phases require maintainer approval.
- Keep domain contracts provider-neutral. Put SDK, REST, MCP, and webhook details in adapters.
- Preserve tenant isolation in every new request, event, query, and test.
- Add or update tests with every behavior change; do not claim a test passed unless it was executed.
- Never commit `.env`, API keys, passwords, customer data, or generated credentials.
- Prefer small, typed, reviewable changes and document architectural decisions.
