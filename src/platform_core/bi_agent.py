"""Power BI agent, project approval and confined operator-facing entry points."""

import argparse
import asyncio
import base64
import gzip
import json
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from .agents import agent_names
from .bi_analysis import covered_dates, forecast, independent_totals, measures, net, trends
from .bi_data import (
    RELATIONSHIPS,
    TABLES,
    BIError,
    Dataset,
    confirmed_sales_days,
    csv_text,
    days,
    load_dataset,
    order_counts,
    sales_complete,
    write_demo,
)
from .bi_native import MODEL, NAME, PAGE_NAMES, json_bytes, pbir, tabular
from .business import WEEKLY_OBJECTIVE, SyntheticSource, WeeklyRow, business_registry
from .contracts import TaskRequest
from .mcp_sources import read_local_source
from .providers import FakeProvider
from .report_document import Language
from .workflow import Principal, State, WorkflowEngine

BI_AGENT_ID = "power_bi"
MAX_PROJECTS = 16
_SUFFIXES = (".pbip", ".pbir", ".pbism", ".tmdl", ".json", ".dax")
WorkResult = TypeVar("WorkResult")


class BIArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BIMeasures(BIArguments):
    measures: dict[
        Annotated[str, Field(max_length=100)], Annotated[str, Field(max_length=4096)]
    ] = Field(min_length=1, max_length=32)


class BIProject(BIArguments):
    language: Language = Language.EN


class BIReceiptRef(BIArguments):
    project_id: UUID


class BIHorizon(BIArguments):
    months: int = Field(3, ge=1, le=12)


class BIOutput(BaseModel):
    result: dict[str, object]


def project_files(data: Dataset, language: Language) -> dict[str, bytes]:
    projection = forecast(data)
    rows = dict(data.rows)
    if projection["status"] == "available":
        rows["Forecast"] = tuple(
            (point["month"], point["estimate_minor"], point["lower_minor"], point["upper_minor"])
            for point in projection["points"]
        )
    native = Dataset(rows, data.sales_control)
    catalog = measures(native)
    return {
        **tabular(native, catalog),
        **pbir(native, catalog, language is Language.AR),
        "analysis-evidence.json": json_bytes(
            {
                "currency": "SAR",
                "source_rows": data.counts,
                "sales_coverage": "confirmed" if sales_complete(data) else "unverified",
                "accounting_reference": independent_totals(data),
                "analytics": trends(data),
                "forecast": projection,
                "engine_execution": "unverified",
            }
        ),
    }


def verify_payloads(files: Mapping[str, bytes], source: Dataset) -> None:
    """Round-trip imported M data independently of the authoring formatter."""
    for table, records in source.rows.items():
        name = f"{MODEL}/definition/tables/{table}.tmdl"
        script = files[name].decode()
        match = re.search(r"Encoded = Text\.Combine\(\{(.*?)\}\),", script, re.S)
        if not match:
            raise BIError("missing_import_payload")
        pieces = re.findall(r'"([A-Za-z0-9+/=]+)"', match[1])
        raw = gzip.decompress(base64.b64decode("".join(pieces), validate=True))
        if raw != csv_text(TABLES[table], iter(records)).encode():
            raise BIError("partition_data_mismatch")


def week_id(day: date) -> str:
    iso = day.isocalendar()
    return f"{iso.year}-W{iso.week:02}"


def week_issues(
    data: Dataset, sunday: date
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    required = [day.isoformat() for day in days(sunday - timedelta(days=6), sunday)]
    counts = order_counts(data)
    expected = data.sales_control or {}
    costs: list[dict[str, object]] = []
    budget: list[dict[str, object]] = []
    for day in required:
        target = expected.get(day)
        if target is None or counts[day] != target:
            costs.append(
                {
                    "source": "Sales",
                    "date": day,
                    "expected_orders": target,
                    "observed_orders": counts[day],
                    "reason": "unknown_expectation" if target is None else "order_count_mismatch",
                }
            )
    for source, dimension, issues in (
        ("Expense", "Branch", costs),
        ("Marketing", "Campaign", costs),
        ("Budget", "Branch", budget),
    ):
        keys = {int(row[0]) for row in data.rows.get(dimension, ())}
        if not keys:
            issues.append({"source": source, "reason": "unknown_expected_keys"})
            continue
        observed: dict[str, set[int]] = {day: set() for day in required}
        for row in data.rows.get(source, ()):
            day = str(row[0])
            if day in observed:
                observed[day].add(int(row[1]))
        valid = covered_dates(data, source, dimension)
        for day in required:
            if day not in valid:
                missing = sorted(keys - observed[day])
                issues.append(
                    {
                        "source": source,
                        "date": day,
                        "reason": "missing_keys" if missing else "conflicting_keys",
                        "missing_ids": missing[:32],
                        "missing_count": len(missing),
                    }
                )
    return costs, budget


async def review_week(data: Dataset) -> dict[str, object]:
    """Check the latest closed ISO week and disclose any fallback and its cause."""
    observed = order_counts(data)
    known_days = observed.keys() | (data.sales_control or {}).keys()
    known_days.update(
        str(row[0]) for source in ("Expense", "Marketing") for row in data.rows.get(source, ())
    )
    if not known_days:
        return {"status": "insufficient_common_week", "reason": "no_period"}
    latest = date.fromisoformat(max(known_days))
    latest_end = latest.toordinal() - (latest.weekday() + 1) % 7
    if latest_end < 7:
        return {"status": "insufficient_common_week", "reason": "no_closed_week"}
    latest_sunday = date.fromordinal(latest_end)
    issues, budget = week_issues(data, latest_sunday)
    period: dict[str, object] = {
        "requested_week": week_id(latest_sunday),
        "period_issues": issues,
        "budget_issues": budget,
    }
    common = {
        date.fromisoformat(value)
        for value in covered_dates(data, "Expense", "Branch")
        & covered_dates(data, "Marketing", "Campaign")
        & confirmed_sales_days(data)
    }
    sunday = max(
        (
            day
            for day in common
            if day.weekday() == 6
            and all(day - timedelta(days=ago) in common for ago in range(1, 7))
        ),
        default=None,
    )
    if sunday is None:
        return {"status": "insufficient_common_week", **period}
    monday = sunday - timedelta(days=6)
    first, last = monday.isoformat(), sunday.isoformat()
    sales = [row for row in data.rows["Sales"] if first <= str(row[1]) <= last]
    expenses = [row for row in data.rows["Expense"] if first <= str(row[0]) <= last]
    marketing = [row for row in data.rows["Marketing"] if first <= str(row[0]) <= last]
    scoped = Dataset(
        {
            **data.rows,
            "Sales": tuple(sales),
            "Expense": tuple(expenses),
            "Marketing": tuple(marketing),
        },
        {day: count for day, count in (data.sales_control or {}).items() if first <= day <= last},
    )
    expected = independent_totals(scoped).get("net_profit_minor")
    if expected is None:
        raise BIError("weekly_review_incomplete_costs")
    source = WeeklyRow(
        source_id="powerbi-week",
        week=week_id(monday),
        orders=len(sales),
        revenue_halalas=sum(net(row[6], row[7], row[8]) for row in sales),
        operating_cost_halalas=sum(int(row[9]) for row in sales)
        + sum(int(row[2]) for row in expenses),
        campaign_spend_halalas=sum(int(row[2]) for row in marketing),
        conversions=sum(int(row[4]) for row in marketing),
        lineage={
            "orders": ("sales-csv",),
            "revenue_halalas": ("sales-csv",),
            "operating_cost_halalas": ("sales-csv", "expense-csv"),
            "campaign_spend_halalas": ("marketing-csv",),
            "conversions": ("marketing-csv",),
        },
    )
    principal = Principal("local-bi", "operator", frozenset(agent_names()))
    engine = WorkflowEngine(
        business_registry(
            FakeProvider(),
            source=SyntheticSource({principal.tenant_id: source}),
        )
    )
    request = TaskRequest(
        tenant_id=principal.tenant_id,
        requested_by=principal.actor_id,
        objective=WEEKLY_OBJECTIVE,
    )
    snapshot = await engine.advance(
        principal, engine.submit(principal, request, "bi-reconciliation")
    )
    if (
        snapshot.state != State.SUCCEEDED
        or snapshot.report is None
        or snapshot.report.output.get("profit_halalas") != expected
    ):
        raise BIError("weekly_reviewer_rejected")
    result: dict[str, object] = {
        "status": "reconciled",
        "week": source.week,
        "profit_minor": expected,
        "agents": [*agent_names(), BI_AGENT_ID],
        **period,
    }
    if latest_sunday != sunday:
        result["latest_candidate_week"] = week_id(latest_sunday)
        result["alternative_week"] = source.week
        result["excluded_weeks"] = [
            week_id(latest_sunday - timedelta(days=offset))
            for offset in range(0, (latest_sunday - sunday).days, 7)
        ]
    return result


def publish(root: Path, project_id: UUID, files: Mapping[str, bytes]) -> Path:
    if not root.is_dir() or root.resolve(strict=True) != root or root.drive.startswith("\\\\"):
        raise BIError("invalid_output_root")
    target = root / project_id.hex
    # Complete and recheck the private staging copy before revealing the project.
    with TemporaryDirectory(dir=root, prefix="bi-") as work:
        staging = Path(work) / project_id.hex
        staging.mkdir()
        for name, payload in files.items():
            path = staging / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(payload)
        if not review_export(staging.parent, project_id, files):
            raise BIError("project_readback_failed")
        if target.exists() or target.is_symlink():
            raise BIError("project_already_exists")
        staging.rename(target)
    return target


def review_export(root: Path, project_id: UUID, expected: Mapping[str, bytes]) -> bool:
    prefix = project_id.hex
    target = root / prefix
    if not target.is_dir() or target.resolve() != target:
        return False
    observed: set[str] = set()
    # Stop early on extras, links, or byte changes. Never execute a saved expression.
    for path in target.rglob("*"):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            return False
        if path.is_dir():
            continue
        name = path.relative_to(target).as_posix()
        if name not in expected:
            return False
        maximum = len(expected[name])
        try:
            blob = read_local_source(root, f"{prefix}/{name}", _SUFFIXES, maximum)
        except (OSError, ValueError):
            return False
        if blob != expected[name]:
            return False
        observed.add(name)
    return observed == expected.keys()


@dataclass(frozen=True)
class ApprovedProject:
    language: Language
    reconciliation: dict[str, object]


class PowerBIAgent:
    def __init__(self, data: Dataset, output: Path) -> None:
        self.data = data
        self.output = output.resolve(strict=True)
        if not self.output.is_dir() or self.output.drive.startswith("\\\\"):
            raise BIError("invalid_output_root")
        self.projects: dict[UUID, ApprovedProject] = {}
        self._generation_lock = asyncio.Lock()
        self._worker_busy = False

    async def _work(self, operation: Callable[[], WorkResult]) -> WorkResult:
        if self._worker_busy:
            raise BIError("powerbi_worker_busy")
        self._worker_busy = True
        task = asyncio.create_task(asyncio.to_thread(operation))

        def clear(completed: asyncio.Task[WorkResult]) -> None:
            self._worker_busy = False
            if not completed.cancelled():
                completed.exception()

        try:
            return await asyncio.shield(task)
        finally:
            if task.done():
                clear(task)
            else:
                task.add_done_callback(clear)

    async def inspect_data_model(self, args: BIArguments) -> BIOutput:
        return BIOutput(
            result={
                "tables": {
                    name: {"rows": count, "key": TABLES[name].key, "columns": TABLES[name].columns}
                    for name, count in self.data.counts.items()
                },
                "relationships": [
                    {
                        "fact": fact,
                        "column": field,
                        "dimension": dim,
                        "cardinality": "many_to_one",
                        "filter_direction": "dimension_to_fact",
                    }
                    for fact, field, dim in RELATIONSHIPS
                    if fact in self.data.rows
                ],
                "currency": "SAR",
                "quality": "passed_at_load",
                "one_row_per_order": True,
            }
        )

    async def generate_dax_measures(self, args: BIArguments) -> BIOutput:
        catalog = await self._work(lambda: measures(self.data))
        return BIOutput(result={"measures": {name: spec.dax for name, spec in catalog.items()}})

    async def validate_dax_measures(self, args: BIMeasures) -> BIOutput:
        catalog, accounting = await self._work(
            lambda: (measures(self.data), independent_totals(self.data))
        )
        rejected = [
            name
            for name, expression in args.measures.items()
            if name not in catalog or expression != catalog[name].dax
        ]
        return BIOutput(
            result={
                "verified": not rejected,
                "rejected_count": len(rejected),
                "accounting_reference": accounting,
                "engine_execution": "unverified",
            }
        )

    async def analyze_business_trends(self, args: BIArguments) -> BIOutput:
        return BIOutput(result=await self._work(lambda: trends(self.data)))

    async def forecast_business_performance(self, args: BIHorizon) -> BIOutput:
        return BIOutput(result=dict(await self._work(lambda: forecast(self.data, args.months))))

    async def generate_powerbi_project(self, args: BIProject) -> BIOutput:
        async with self._generation_lock:
            if len(self.projects) >= MAX_PROJECTS:
                raise BIError("project_session_limit")
            reconciliation = await review_week(self.data)
            files = await self._work(lambda: self._prepare(args.language, reconciliation))
            key = uuid4()
            target = publish(self.output, key, files)
            self.projects[key] = ApprovedProject(args.language, reconciliation)
        return BIOutput(
            result={
                "project_id": str(key),
                "folder": target.name,
                "entry": f"{NAME}.pbip",
                "pages": len(PAGE_NAMES),
                "files": len(files),
                "verified_static": True,
                "engine_execution": "unverified",
                "weekly_review": reconciliation,
            }
        )

    def _prepare(self, language: Language, reconciliation: dict[str, object]) -> dict[str, bytes]:
        files = project_files(self.data, language)
        verify_payloads(files, self.data)
        files["review.json"] = json_bytes({"language": language, "weekly_review": reconciliation})
        return files

    async def review_powerbi_project(self, args: BIReceiptRef) -> BIOutput:
        approved = self.projects.get(args.project_id)
        if approved is None:
            raise BIError("project_not_in_session")
        verified = await self._work(
            lambda: review_export(
                self.output,
                args.project_id,
                self._prepare(approved.language, approved.reconciliation),
            )
        )
        return BIOutput(result={"verified_static": verified, "engine_execution": "unverified"})


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Prepare and verify portable local Power BI projects."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo-data", help="Generate deterministic synthetic input tables.")
    demo.add_argument("directory", type=Path)
    for command in ("inspect", "project", "review", "dax", "trends", "forecast"):
        sub = commands.add_parser(command)
        sub.add_argument("--data", type=Path, required=True)
        if command in ("project", "review"):
            sub.add_argument("--output", type=Path, required=True)
            sub.add_argument(
                "--language", type=Language, choices=list(Language), default=Language.EN
            )
        if command == "review":
            sub.add_argument("--project-id", type=UUID, required=True)
        if command == "forecast":
            sub.add_argument("--months", type=int, default=3)
    args = parser.parse_args(argv)

    async def run() -> BIOutput:
        data = await asyncio.to_thread(load_dataset, args.data)
        agent = PowerBIAgent(
            data, args.output if args.command in ("project", "review") else args.data
        )
        if args.command == "review":
            reconciliation = await review_week(data)
            agent.projects[args.project_id] = ApprovedProject(args.language, reconciliation)
            return await agent.review_powerbi_project(BIReceiptRef(project_id=args.project_id))
        if args.command == "project":
            return await agent.generate_powerbi_project(BIProject(language=args.language))
        if args.command == "forecast":
            return await agent.forecast_business_performance(BIHorizon(months=args.months))
        handlers = {
            "inspect": agent.inspect_data_model,
            "dax": agent.generate_dax_measures,
            "trends": agent.analyze_business_trends,
        }
        return await handlers[args.command](BIArguments())

    try:
        if args.command == "demo-data":
            write_demo(args.directory)
            return 0
        output = asyncio.run(run())
    except (BIError, OSError, ValueError) as exc:
        print(
            str(exc) if isinstance(exc, BIError) else "power_bi_input_or_output_error",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(output.result))
    return 0 if output.result.get("verified_static") is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
