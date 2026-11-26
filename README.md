# Enterprise Multi-Agent AI Platform

Internal orchestration engine for the provider-neutral enterprise AI platform.

## Scope

Phase 2A adds a bounded, in-memory workflow engine and a weekly report demonstration for two synthetic tenants.

## Local setup

```powershell
uv sync --locked --python 3.12 --all-extras
uv pip check
uv run --no-sync pytest
uv run --no-sync ruff check .
uv run --no-sync mypy
uv run --no-sync python -m platform_core.demo
uv export --locked --all-extras --no-emit-project --no-hashes --output-file .venv/audit-requirements.txt
uv run --no-sync pip-audit -r .venv/audit-requirements.txt --no-deps --disable-pip --strict --progress-spinner off
uv run --no-sync uvicorn platform_core.api:app --host 127.0.0.1 --port 8000
```

Use uv 0.13.10 with a supported Python 3.11–3.13 interpreter. The lockfile includes the development tools and optional SDK and database dependencies. Use `uv sync --locked` for the base runtime. The development server exposes `/health`, `/openapi.json` and `/docs` without credentials.

The demo prints approved synthetic reports, an example of revision after a profit mismatch, and a denied cross-tenant read. The Fake Provider classifies intent with local rules and reports simulated token counts. All report figures are computed by deterministic Python workers.

Copy `.env.example` to `.env` for future local configuration. Never commit secrets.

See [ARCHITECTURE.md](ARCHITECTURE.md), [ROADMAP.md](ROADMAP.md), [SECURITY.md](SECURITY.md), and [AGENTS.md](AGENTS.md).
