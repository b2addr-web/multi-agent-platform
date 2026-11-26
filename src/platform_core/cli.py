"""Local entry point for the existing reviewed weekly reporting workflow."""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from .agents import agent_names
from .business import (
    MAX_INPUT_BYTES,
    WEEKLY_OBJECTIVE,
    SyntheticSource,
    WeeklyRow,
    business_registry,
)
from .contracts import TaskRequest
from .demo import main as run_demo
from .providers import FakeProvider
from .workflow import Principal, State, WorkflowEngine


def read_weekly_row(path: Path) -> WeeklyRow:
    if not path.is_file():
        raise ValueError("Input must be a local regular file")
    with path.open("rb") as stream:
        payload = stream.read(MAX_INPUT_BYTES + 1)
    if len(payload) > MAX_INPUT_BYTES:
        raise ValueError("Input exceeds 64 KiB")
    return WeeklyRow.model_validate_json(payload)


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
            ensure_ascii=False,
        )
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the local multi-agent reporting workflow.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="Run the two-tenant synthetic scenarios.")
    weekly = commands.add_parser("weekly", help="Review a weekly snapshot from a local JSON file.")
    weekly.add_argument("--input", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "demo":
        asyncio.run(run_demo())
        return 0
    try:
        row = read_weekly_row(args.input)
    except (OSError, ValidationError, ValueError):
        print("Cannot read the weekly JSON. Check the schema and 64 KiB limit.", file=sys.stderr)
        return 2
    return asyncio.run(weekly_report(row))


if __name__ == "__main__":
    raise SystemExit(main())
