# Enterprise Multi-Agent AI Platform

Phase 1 foundation for a provider-neutral, multi-tenant enterprise AI platform.

## Scope

This phase establishes contracts, boundaries, documentation, synthetic fixtures, and automated checks. It does not connect to customer systems, real data, paid services, or production infrastructure.

## Local setup

```powershell
uv sync --locked --python 3.12 --all-extras
uv pip check
uv run --no-sync pytest
uv run --no-sync ruff check .
uv run --no-sync mypy
uv export --locked --all-extras --no-emit-project --no-hashes --output-file .venv/audit-requirements.txt
uv run --no-sync pip-audit -r .venv/audit-requirements.txt --no-deps --disable-pip --strict --progress-spinner off
uv run --no-sync uvicorn platform_core.api:app --host 127.0.0.1 --port 8000
```

Use uv 0.13.10 with a supported Python 3.11–3.13 interpreter. The lockfile includes the development tools and both optional adapters' dependencies. Use `uv sync --locked` for the base runtime. The development server exposes `/health`, `/openapi.json` and `/docs` without credentials.

Copy `.env.example` to `.env` for future local configuration. Never commit secrets.

See [ARCHITECTURE.md](ARCHITECTURE.md), [ROADMAP.md](ROADMAP.md), [SECURITY.md](SECURITY.md), and [AGENTS.md](AGENTS.md).
