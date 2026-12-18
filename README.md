# Multi-Agent AI System

[العربية](README.ar.md) · [Architecture](ARCHITECTURE.md) · [Roadmap](ROADMAP.md)

Turn separate sales, finance and marketing snapshots into one reviewed weekly business report. Seven agents run locally through a CLI or a compatible MCP client. Default operation requires neither an account nor an API key.

The optional eighth agent builds portable local Power BI projects, reconciles analytics and exposes seven additional MCP tools. [Power BI guide](docs/POWERBI.md)

Release resources: [v0.1.0 notes](docs/RELEASE-NOTES-v0.1.0.md) · [Data sources](docs/DATA-HUB.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

## Quick start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run these commands from the project directory. The first command supplies Python 3.12 if your environment lacks a discoverable interpreter. The project declares Python 3.11–3.13.

```sh
uv python install 3.12
uv sync --locked --python 3.12
uv run --no-sync multi-agent demo
uv run --no-sync multi-agent weekly --input examples/weekly.json
```

The demo exercises two synthetic tenants, a corrected profit, and a denied cross-tenant read. The weekly command reads one local regular JSON file up to 64 KiB and prints the reviewed report to stdout. Use the example as the schema. Amounts are integer halalas and the current workflow supports SAR. The example yields 42 orders, 12,500 SAR in revenue, and 4,300 SAR in profit. Invalid input exits with status 2 and workflow failure with status 1.

Generate the mixed-source fixture and export the same reviewed snapshot in both languages.

```sh
uv sync --locked --python 3.12 --extra mcp --extra excel --extra reports
uv run --no-sync python -m examples.build_hub_demo
uv run --no-sync multi-agent quality --config examples/hub.toml
mkdir report-output
uv run --no-sync multi-agent report --config examples/hub.toml --source weekly-hub --output-dir report-output --language ar --language en --format pdf --format xlsx --format pptx --format md --format json
```

Launch stdio from a compatible client. Use absolute paths for the executable, configuration and output directory in client settings. To inspect supported startup arguments, run `uv run --no-sync python -m platform_core.mcp_server --help`. [Client setup](docs/MCP.md) · [Optional Ollama setup](docs/AI.md)

Use `ask` to select an approved operation in Arabic or English.

```sh
uv run --no-sync multi-agent ask --config examples/hub.toml --source weekly-hub --request "Analyze financial performance."
uv run --no-sync multi-agent ask --config examples/hub.toml --source weekly-hub --request "Review a previous report." --review-file saved-report.json
```

The router recognizes explicit sales, finance, marketing, comprehensive report, and previous report review requests. It rejects unsupported and compound requests before opening data sources. The review command accepts a saved `ask` or `weekly --config` JSON response and a JSON report export. When reviewed claims are present they are checked against source values, citations and priority. Legacy outputs receive a numbers-and-sources result. PDF and Office files exercise the separate export verification path.

## How a report is built

```mermaid
flowchart LR
    A["CLI or local MCP client"] --> M["Manager · bounded workflow"]
    H["Read-only connectors"] --> D["Data · validate and normalize"]
    M --> D
    D --> S["Sales"]
    D --> F["Finance"]
    D --> K["Marketing"]
    S --> R["Reporting"]
    F --> R
    K --> R
    R --> V["Reviewer · reconcile numbers and sources"]
    V -->|Correction requested| R
    V -->|Approved| E["Verify and export · PDF / XLSX / PPTX / MD / JSON"]
```

| Agent | Responsibility |
| --- | --- |
| Manager | Validates and schedules the workflow, gates and bounded corrections |
| Data | Supplies the scoped, validated snapshot and source lineage |
| Sales | Calculates order and revenue totals |
| Finance | Reconciles operating costs, campaign spend and net profit |
| Marketing | Calculates campaign spend and recorded conversions |
| Reporting | Combines the reconciled metrics into one draft and renders approved exports |
| Reviewer | Recomputes the metrics, checks citations and requests a correction when needed |

The data hub reads Excel, CSV, JSON, SQLite, PostgreSQL, REST and authorized external MCP. [Connector guide and configuration examples](docs/DATA-HUB.md)

## Export reviewed reports

The optional `reports` extra adds local PDF, Excel and PowerPoint export. Generate Arabic and English files from one approved run, or use Markdown and JSON on the core installation. The [reporting guide](docs/REPORTING.md) covers CLI, MCP, templates and sample generation.

[![English synthetic report preview](docs/media/report-en.png)](docs/media/report-en.png)

[Arabic report preview](docs/media/report-ar.png)

## Docker

```sh
docker build --tag multi-agent-local .
docker run --rm --network none --read-only multi-agent-local
docker run --rm --network none --read-only multi-agent-local weekly --input /opt/app/examples/weekly.json
```

The build downloads the official Python base image and locked dependencies. The CLI runs as a non-root user with no published ports. To use your own input, mount only that file read-only and pass its container path to `--input`.

## Development

```sh
uv sync --locked --python 3.12 --all-extras
uv run --no-sync pytest
uv run --no-sync ruff check .
uv run --no-sync mypy
uv export --locked --all-extras --no-emit-project --no-hashes --output-file .venv/audit-requirements.txt
uv run --no-sync pip-audit -r .venv/audit-requirements.txt --no-deps --disable-pip --strict --progress-spinner off
```

The existing health interface is available via `uv sync --locked --extra http` and `uv run --no-sync uvicorn platform_core.api:app --host 127.0.0.1 --port 8000`. It exposes health and API documentation. The optional OpenAI adapter is available to Python integrators via the `openai` extra and requires explicit credentials. The CLI uses the offline Fake Provider.

## Local MCP tools

| Tool | Purpose |
| --- | --- |
| `list_agents` | Lists the seven roles |
| `get_agent_info` | Describes an agent's scope |
| `list_data_sources` | Lists configured source IDs |
| `analyze_sales` | Runs weekly sales analysis |
| `analyze_finance` | Runs weekly finance analysis |
| `analyze_marketing` | Runs weekly marketing analysis |
| `generate_business_report` | Runs all seven agents |
| `review_report` | Reconciles a candidate against its source |
| `run_demo` | Exercises the synthetic workflow |
| `list_connector_types` | Lists read-only connector types with a hub configured |
| `get_source_schema` | Shows configured hub schema and mappings |
| `check_data_quality` | Summarizes hub validation |
| `request_approved_report` | Creates a session-scoped approved snapshot |
| `export_approved_report` | Verifies and publishes one locale and format locally |
| `get_report_status` | Returns approval and export receipts |
| `get_report_review` | Returns checks, corrections and citations |

The core server exposes nine tools. The hub adds three with `--config`. The last four require an operator-provided `--report-output`.

## Modes and compatibility

Deterministic mode calculates and reviews every metric in Python. The optional `ai` extra lets Ollama choose evidence-backed interpretations within a fixed schema. Calculations and document wording remain deterministic. External model adapters require explicit configuration and consent to share aggregate data. [Modes and examples](docs/AI.md)

| Path | Release evidence |
| --- | --- |
| Windows and Linux | See the [release verification record](docs/RELEASE-QA.md) for runs and versions |
| macOS | UNVERIFIED |
| MCP SDK client and Codex | See the [client test matrix](docs/MCP-COMPATIBILITY.md) for the tested operations |
| ChatGPT, Claude Desktop, Claude Code and VS Code Copilot | UNVERIFIED unless indicated in the client matrix |
| Bilingual reports | Five formats verified by independent file checks. Native Office visual compatibility is tracked in the verification record |
| GitHub Actions | Workflow prepared and statically validated. Hosted execution is unverified |

The report covers a single ISO week in SAR. The MCP server is local stdio with session-local approvals. Programmatic workflow identity checks rely on the caller's trusted composition root. See [Security](SECURITY.md) for data boundaries and current deployment limits.

See [MCP compatibility](docs/MCP-COMPATIBILITY.md), [Contributing](CONTRIBUTING.md), [Security](SECURITY.md), [Changelog](CHANGELOG.md), and the [Apache 2.0 license](LICENSE). [Third-party notices](NOTICE) and [dependency licensing](docs/LICENSING.md).
