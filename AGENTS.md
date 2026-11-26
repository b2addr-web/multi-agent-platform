# Contributor and agent guidance

- This repository is Phase 1 only. Do not implement external integrations or real-data workflows without explicit approval.
- Keep domain contracts provider-neutral. Put SDK, REST, MCP, and webhook details in adapters.
- Preserve tenant isolation in every new request, event, query, and test.
- Add or update tests with every behavior change; do not claim a test passed unless it was executed.
- Never commit `.env`, API keys, passwords, customer data, or generated credentials.
- Prefer small, typed, reviewable changes and document architectural decisions.
