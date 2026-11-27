# v0.1.0 — Draft release notes

The first proposed release brings local, reviewed business reporting to the terminal and MCP clients.

- Seven agents coordinate weekly business analysis with explicit dependencies, a deterministic reviewer and bounded corrections.
- The read-only data hub combines Excel, CSV and JSON in the included synthetic example and offers SQLite, PostgreSQL, REST and MCP adapters.
- A single approved snapshot can generate Arabic and English PDF, Excel, PowerPoint, Markdown and JSON. Each export is verified locally and gets a receipt.
- The default workflow runs without model credentials. Ollama can select interpretations within a predefined set of evidence-backed choices.
- The stdio server exposes 16 tools with the data hub and report directory enabled.

Start with the [quick start](../README.md#quick-start) and read the [verification record](RELEASE-QA.md) for the exact compatibility scope.

The workflow covers one ISO week in SAR. Set up separate trusted processes for clients that should see different datasets. Native Office Arabic rendering, macOS and GitHub-hosted CI track separate verification statuses.

Release approval includes project licensing and confirmation of the published Git metadata. The proposed project license is Apache-2.0. The bundled font includes its own upstream license. [Dependency and distribution review](LICENSING.md)
