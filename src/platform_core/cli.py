"""Local entry point for the existing reviewed weekly reporting workflow."""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, StrictInt, ValidationError

from .agents import agent_names
from .ai_config import runtime_config
from .business import (
    MAX_INPUT_BYTES,
    WEEKLY_OBJECTIVE,
    SyntheticSource,
    WeeklyRow,
    business_registry,
)
from .contracts import TaskRequest
from .demo import main as run_demo
from .intent import Intent, classify_request
from .json_input import load_json
from .mcp_server import LocalTools, ReviewArguments, SourceArguments, ToolFailure
from .providers import FakeProvider
from .report_document import KEYS, MONEY, Format, Language, ReportError, load_theme
from .report_service import ReportCatalog
from .workflow import Principal, State, WorkflowEngine


def _read_local_json(path: Path) -> bytes:
    if not path.is_file():
        raise ValueError("Input must be a local regular file")
    with path.open("rb") as stream:
        payload = stream.read(MAX_INPUT_BYTES + 1)
    if len(payload) > MAX_INPUT_BYTES:
        raise ValueError("Input exceeds 64 KiB")
    return payload


def read_weekly_row(path: Path) -> WeeklyRow:
    row = WeeklyRow.model_validate(load_json(_read_local_json(path)))
    if "lineage" in row.model_fields_set:
        raise ValueError("Only the hub assigns physical lineage")
    return row


class SavedMetric(BaseModel):
    key: str
    value: StrictInt
    unit: str


def _review_input(source_id: str, path: Path) -> ReviewArguments:
    payload = load_json(_read_local_json(path))
    if not isinstance(payload, dict):
        raise ValueError("Invalid saved report")
    if "report" in payload and "metrics" in payload:
        raise ValueError("Ambiguous saved report format")
    numbers = payload.get("report")
    claims = payload.get("claims", [])
    if "operating_result" in payload:
        advice = payload.get("advice")
        if isinstance(advice, dict) and advice.get("verified") is True:
            reviewed_claims = advice.get("findings")
            if (
                not isinstance(reviewed_claims, list)
                or payload["operating_result"] not in reviewed_claims
            ):
                raise ValueError("Conflicting saved finance claim")
        else:
            reviewed_claims = [payload["operating_result"]]
        if "claims" in payload and claims != reviewed_claims:
            raise ValueError("Conflicting saved claims")
        claims = reviewed_claims
    if numbers is None and isinstance(payload.get("metrics"), list):
        rows = [SavedMetric.model_validate(metric) for metric in payload["metrics"]]
        metrics = {row.key: row.value for row in rows}
        if (
            len(rows) != len(KEYS)
            or set(metrics) != set(KEYS)
            or any(row.unit != ("halalas" if row.key in MONEY else "count") for row in rows)
        ):
            raise ValueError("Invalid exported metrics")
        chart = payload.get("chart")
        values = chart.get("values") if isinstance(chart, dict) else None
        if (
            not isinstance(chart, dict)
            or chart.get("keys") != list(MONEY)
            or chart.get("unit") != "halalas"
            or not isinstance(values, list)
            or any(type(value) is not int for value in values)
            or values != [metrics[key] for key in MONEY]
        ):
            raise ValueError("Invalid chart values")
        numbers = {
            "kind": "weekly_report",
            "week": payload.get("week"),
            "currency": payload.get("currency"),
            **metrics,
        }
    return ReviewArguments.model_validate(
        {
            "source_id": source_id,
            "report": numbers,
            "sources": payload.get("sources"),
            "claims": claims,
        }
    )


async def requested_analysis(
    path: Path, source_id: str, request: str, review_file: Path | None
) -> int:
    intent = classify_request(request)
    if intent is Intent.UNSUPPORTED:
        print("unsupported_request", file=sys.stderr)
        return 2
    if (intent is Intent.REVIEW) != (review_file is not None):
        print("review_file_required_for_review_only", file=sys.stderr)
        return 2
    try:
        arguments = SourceArguments(source_id=source_id)
        review = _review_input(source_id, review_file) if review_file is not None else None
        settings, sources, hub = await runtime_config(path)
        tools = LocalTools(sources, settings, hub=hub)
        if review is not None:
            reviewed = await tools.review_report(review)
            scope = "numbers_sources_claims" if review.claims else "numbers_sources"
            print(json.dumps({**reviewed.model_dump(mode="json"), "scope": scope}))
            return 0 if reviewed.verified else 1
        workflows = {
            Intent.SALES: tools.analyze_sales,
            Intent.FINANCE: tools.analyze_finance,
            Intent.MARKETING: tools.analyze_marketing,
            Intent.REPORT: tools.generate_business_report,
        }
        result = await workflows[intent](arguments)
    except ToolFailure as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError, KeyError, RecursionError):
        print("invalid_request_input", file=sys.stderr)
        return 2
    print(json.dumps(result.model_dump(mode="json", exclude_none=True)))
    return 0


async def weekly_report(row: WeeklyRow) -> int:
    principal = Principal("local", "cli", frozenset(agent_names()))
    source = SyntheticSource({principal.tenant_id: row})
    engine = WorkflowEngine(business_registry(FakeProvider(), source=source))
    request = TaskRequest(
        tenant_id=principal.tenant_id, requested_by=principal.actor_id, objective=WEEKLY_OBJECTIVE
    )
    result = await engine.advance(principal, engine.submit(principal, request, "weekly"))
    if result.state != State.SUCCEEDED or result.report is None:
        print("The workflow could not approve a report.", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "execution_id": str(result.id),
                "state": result.state,
                "sources": result.report.sources,
                "report": result.report.output,
            },
        )
    )
    return 0


async def configured_report(path: Path, source_id: str) -> int:
    try:
        settings, sources, hub = await runtime_config(path)
        arguments = SourceArguments(source_id=source_id)
    except (OSError, RuntimeError, ValueError):
        print("Invalid configuration or source identifier.", file=sys.stderr)
        return 2
    try:
        report = await LocalTools(sources, settings, hub=hub).generate_business_report(arguments)
    except ToolFailure as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Invalid model instruction configuration.", file=sys.stderr)
        return 2
    print(json.dumps(report.model_dump(mode="json", exclude_none=True)))
    return 0


async def inspect_hub(path: Path) -> int:
    try:
        settings, sources, hub = await runtime_config(path)
    except (OSError, RuntimeError, ValueError):
        print("Invalid hub configuration.", file=sys.stderr)
        return 2
    if hub is None:
        print("A hub configuration is required.", file=sys.stderr)
        return 2
    print(json.dumps(LocalTools(sources, settings, hub=hub).quality().model_dump(mode="json")))
    return 0 if hub.row is not None else 1


async def publish_report(
    config: Path,
    source: str,
    directory: Path,
    theme: Path | None,
    languages: list[Language],
    formats: list[Format],
) -> int:
    try:
        settings, sources, hub = await runtime_config(config)
        arguments = SourceArguments(source_id=source)
        catalog = ReportCatalog(directory, load_theme(theme))
        tools = LocalTools(sources, settings, hub=hub, reports=catalog)
        status = await tools.request_approved_report(arguments)
        for language in dict.fromkeys(languages):
            for fmt in dict.fromkeys(formats):
                await catalog.export(status.report_id, language, fmt)
    except (ToolFailure, ReportError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError):
        print("Invalid report configuration.", file=sys.stderr)
        return 2
    print(json.dumps(catalog.status(status.report_id).model_dump(mode="json")))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    tokens = list(sys.argv[1:] if argv is None else argv)
    if tokens[:1] == ["bi"]:
        from .bi_agent import main as powerbi_main

        return powerbi_main(tokens[1:])
    parser = argparse.ArgumentParser(description="Run the local multi-agent reporting workflow.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="Run the two-tenant synthetic scenarios.")
    ask = commands.add_parser("ask", help="Route a supported Arabic or English request.")
    ask.add_argument("--config", type=Path, required=True)
    ask.add_argument("--source", required=True)
    ask.add_argument("--request", required=True)
    ask.add_argument("--review-file", type=Path, help="Saved JSON for a previous report.")
    quality = commands.add_parser("quality", help="Inspect configured sources without raw records.")
    quality.add_argument("--config", type=Path, required=True)
    report = commands.add_parser("report", help="Generate once and export a reviewed report.")
    report.add_argument("--config", type=Path, required=True)
    report.add_argument("--source", required=True)
    report.add_argument("--output-dir", type=Path, required=True)
    report.add_argument("--theme", type=Path)
    report.add_argument("--language", type=Language, choices=list(Language), action="append")
    report.add_argument(
        "--format", type=Format, choices=list(Format), action="append", required=True
    )
    weekly = commands.add_parser("weekly", help="Review a weekly snapshot from a local JSON file.")
    selection = weekly.add_mutually_exclusive_group(required=True)
    selection.add_argument("--input", type=Path)
    selection.add_argument("--config", type=Path)
    weekly.add_argument("--source", help="Authorized source ID from the TOML configuration.")
    commands.add_parser("bi", help="Build and review local Power BI projects.")
    args = parser.parse_args(tokens)
    if args.command == "demo":
        asyncio.run(run_demo())
        return 0
    if args.command == "ask":
        return asyncio.run(
            requested_analysis(args.config, args.source, args.request, args.review_file)
        )
    if args.command == "quality":
        return asyncio.run(inspect_hub(args.config))
    if args.command == "report":
        return asyncio.run(
            publish_report(
                args.config,
                args.source,
                args.output_dir,
                args.theme,
                args.language or [Language.EN],
                args.format,
            )
        )
    if args.config is not None:
        if not args.source:
            parser.error("--config requires --source")
        return asyncio.run(configured_report(args.config, args.source))
    if args.source is not None:
        parser.error("--source requires --config")
    try:
        row = read_weekly_row(args.input)
    except (OSError, ValidationError, ValueError):
        print("Cannot read the weekly JSON. Check the schema and 64 KiB limit.", file=sys.stderr)
        return 2
    return asyncio.run(weekly_report(row))


if __name__ == "__main__":
    raise SystemExit(main())
