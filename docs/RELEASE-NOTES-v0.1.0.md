# v0.1.0 — Draft release notes

The first proposed release brings local, reviewed business reporting to the terminal and MCP clients.

- Seven agents coordinate weekly business analysis with explicit dependencies, a deterministic reviewer and bounded corrections.
- The read-only data hub combines Excel, CSV and JSON in the included synthetic example and offers SQLite, PostgreSQL, REST and MCP adapters.
- A single approved snapshot can generate Arabic and English PDF, Excel, PowerPoint, Markdown and JSON. Each export is verified locally and gets a receipt.
- The default workflow runs without model credentials. Ollama can select interpretations within a predefined set of evidence-backed choices.
- The optional Power BI agent adds seven tools to the base, hub and reporting catalog, for 23 tools with all options enabled.
- Power BI checks daily sales counts from an independent control, verifies branch and campaign coverage, and identifies the requested and alternate weeks explicitly. Missing budget data blocks budget comparisons.
- Power BI keeps calendar slicers separate from monthly charts, separates metrics that have different units, and bounds background rendering after cancellation.

Start with the [quick start](../README.md#quick-start) and read the [verification record](RELEASE-QA.md) for the exact compatibility scope.

The workflow covers one ISO week in SAR. Set up separate trusted processes for clients that should see different datasets. Desktop and client compatibility follow the evidence accompanying the release candidate. Unverified drill-through and client interactions are outside the supported scope.

The project is licensed under Apache-2.0 with the maintainer's approval. The bundled font includes its own upstream license. Public release approval remains pending. [Dependency and distribution review](LICENSING.md)

The [December agent and Desktop verification](AGENT-QUALITY.md) records 207 Windows tests, all 23 MCP calls, two installed local model evaluations, and 92 native DAX comparisons across Arabic and English. Scoped model assistance and bounded colloquial Arabic routing are included.
