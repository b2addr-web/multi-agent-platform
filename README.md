# Enterprise Multi-Agent AI Platform

Phase 1 foundation for a provider-neutral, multi-tenant enterprise AI platform.

## Scope

This phase establishes contracts, boundaries, documentation, synthetic fixtures, and automated checks. It does not connect to customer systems, real data, paid services, or production infrastructure.

## Local setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
```

Copy `.env.example` to `.env` only for local configuration. Never commit secrets.

See [ARCHITECTURE.md](ARCHITECTURE.md), [ROADMAP.md](ROADMAP.md), [SECURITY.md](SECURITY.md), and [AGENTS.md](AGENTS.md).
