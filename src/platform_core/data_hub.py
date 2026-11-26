"""Read and assemble a weekly snapshot from explicitly authorized connectors."""

import asyncio
from pathlib import Path

from .business import WeeklyRow
from .data_connectors import ConnectorRegistry, Context, default_registry
from .data_schema import (
    METRICS,
    Domain,
    HubError,
    HubSettings,
    HubSnapshot,
    Quality,
    Record,
    normalize,
)


async def load_hub(
    settings: HubSettings,
    parent: Path,
    registry: ConnectorRegistry | None = None,
) -> HubSnapshot:
    registry = registry or default_registry()
    context = Context(
        parent / settings.root, frozenset(settings.allowed_origins), settings.timeout_seconds
    )
    reports = {
        spec.id: Quality(source_id=spec.id, kind=spec.kind, domain=spec.domain)
        for spec in settings.sources
    }
    jobs = asyncio.Semaphore(4)

    async def read(source_id: str) -> list[Record]:
        spec = specs[source_id]
        quality = reports[source_id]
        try:
            async with jobs:
                data = await registry.read(context, spec)
            return normalize(data, spec, settings.week, quality)
        except HubError as exc:
            quality.note(str(exc))
        except TimeoutError:
            quality.note("source_timeout")
        except (OSError, ValueError):
            quality.note("source_refused_or_invalid")
        except Exception:
            quality.note("source_read_failed")
        return []

    specs = {spec.id: spec for spec in settings.sources}
    records = await asyncio.gather(*(read(source_id) for source_id in specs))
    seen: dict[tuple[Domain, str], tuple[str, int]] = {}
    indexed = dict(zip(specs, records, strict=True))
    present: set[Domain] = set()
    totals: dict[str, int] = {}
    evidence: dict[str, dict[str, tuple[int, ...]]] = {}
    for source_id, values in indexed.items():
        domain = specs[source_id].domain
        usable = [(record.row, record.values) for record in values if record.values is not None]
        if usable:
            present.add(domain)
        for record in values:
            key = (domain, record.identity)
            if key in seen:
                original_source, original_row = seen[key]
                if not any(
                    issue.code == "duplicate_record" and issue.row == original_row
                    for issue in reports[original_source].issues
                ):
                    reports[original_source].note("duplicate_record", "record_id", original_row)
                reports[source_id].note("duplicate_record", "record_id", record.row)
            else:
                seen[key] = (source_id, record.row)
        for field in METRICS[domain]:
            if usable:
                totals[field] = totals.get(field, 0) + sum(metrics[field] for _, metrics in usable)
                evidence.setdefault(field, {})[source_id] = tuple(index for index, _ in usable)
    missing = tuple(domain for domain in Domain if domain not in present)
    row = None
    if not missing and all(report.issue_count == 0 for report in reports.values()):
        evidence["profit_halalas"] = {
            source_id: row_numbers
            for field in ("revenue_halalas", "operating_cost_halalas", "campaign_spend_halalas")
            for source_id, row_numbers in evidence[field].items()
        }
        row = WeeklyRow.model_validate(
            {
                "source_id": settings.id,
                "week": settings.week,
                "currency": "SAR",
                **totals,
                "lineage": {field: tuple(sorted(sources)) for field, sources in evidence.items()},
            }
        )
    return HubSnapshot(settings.id, reports, row, evidence if row is not None else {}, missing)
