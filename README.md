# Multi-Agent AI System

[العربية](README.ar.md) · [Architecture](ARCHITECTURE.md) · [Roadmap](ROADMAP.md)

Run a reviewed weekly business report locally with seven agents. After installation, the default CLI works offline with deterministic workers and a simulated intent classifier.

## Install and run

Install Python 3.11–3.13 and [uv](https://docs.astral.sh/uv/getting-started/installation/), then run these commands from the project directory.

```sh
uv sync --locked --python 3.12
uv run --no-sync multi-agent demo
uv run --no-sync multi-agent weekly --input examples/weekly.json
```

The demo exercises two synthetic tenants, a corrected profit, and a denied cross-tenant read. The weekly command reads one local regular JSON file up to 64 KiB and prints the reviewed report to stdout. Use the example as the schema. Amounts are integer halalas and the current workflow supports SAR. The example yields 42 orders, 12,500 SAR in revenue, and 4,300 SAR in profit. Invalid input exits with status 2 and workflow failure with status 1.

## Export reviewed reports

The optional `reports` extra adds local PDF, Excel and PowerPoint export. Generate Arabic and English files from one approved run, or use Markdown and JSON on the core installation. The [reporting guide](docs/REPORTING.md) covers CLI, MCP, templates and sample generation.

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

## Local MCP

Install the optional extra with `uv sync --locked --extra mcp`. A compatible client can launch `python -m platform_core.mcp_server` over stdio. See the [MCP setup guide](docs/MCP.md) for client templates and source configuration.

The [data hub guide](docs/DATA-HUB.md) shows how to combine separately configured sales, finance, and marketing sources, inspect data quality and track report lineage.

Install `uv sync --locked --extra ai` to enable optional local Ollama and cloud model adapters. The default CLI and MCP remain deterministic. [Modes, configuration, and examples](docs/AI.md)

See [MCP compatibility](docs/MCP-COMPATIBILITY.md), [Contributing](CONTRIBUTING.md), [Security](SECURITY.md), [Changelog](CHANGELOG.md), and the [license proposal](docs/LICENSING.md).
