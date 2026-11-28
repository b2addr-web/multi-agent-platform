"""Independent expectations for weekly business and transport boundaries."""

import asyncio
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from pydantic import ValidationError
from test_data_hub import fixture_config  # noqa: F401

from platform_core.agents import agent_names
from platform_core.ai_config import runtime_config
from platform_core.business import Reviewer, WeeklyRow
from platform_core.data_schema import MAX_ROWS
from platform_core.mcp_server import MAX_STDIN_CHARS, LocalTools, SourceArguments
from platform_core.providers import FakeProvider, ModelBudget, OpenAIAdapter
from platform_core.workflow import Finding


def snapshot(**changes: object) -> WeeklyRow:
    return WeeklyRow.model_validate(
        {
            "source_id": "independent-week",
            "week": "2025-W10",
            "orders": 25,
            "revenue_halalas": 250_000,
            "operating_cost_halalas": 150_000,
            "campaign_spend_halalas": 40_000,
            "conversions": 3,
            **changes,
        }
    )


@pytest.mark.parametrize(
    ("orders", "revenue", "conversions", "profit"),
    [(25, 250_000, 3, 60_000), (1, 40_000, 0, -150_000), (90, 190_000, 55, 0)],
)
def test_independent_weekly_oracle(
    orders: int, revenue: int, conversions: int, profit: int
) -> None:
    row = snapshot(orders=orders, revenue_halalas=revenue, conversions=conversions)
    result = asyncio.run(
        LocalTools({row.source_id: row}).generate_business_report(
            SourceArguments(source_id=row.source_id)
        )
    )
    assert tuple(result.agents) == tuple(agent_names())
    assert result.report.orders == orders
    assert result.report.profit_halalas == profit
    assert result.report.conversions == conversions
    review = result.report.model_dump()
    assert not Reviewer.findings(row, row, review, result.sources, row.citations)
    review["profit_halalas"] = profit + 1
    assert Reviewer.findings(row, row, review, result.sources, row.citations) == [Finding.PROFIT]
    assert Finding.SOURCE in Reviewer.findings(row, row, review, ["unapproved"], row.citations)


@pytest.mark.parametrize(
    "changes",
    [
        {"orders": -1},
        {"conversions": -1},
        {"week": "2025-W53"},
        {"source_id": "not an identifier"},
        {"currency": "USD"},
    ],
)
def test_legacy_snapshot_rejects_out_of_contract_data(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        snapshot(**changes)


@pytest.mark.parametrize(
    "objective",
    ["", "inventory forecast", "not a weekly report", "weekly report and forecast"],
)
def test_ambiguous_or_unsupported_intent_is_declined(objective: str) -> None:
    reply = asyncio.run(FakeProvider().classify(objective, ModelBudget(1024, 32, Decimal(0))))
    assert reply.text == "unsupported"


def test_optional_legacy_adapter_repr_omits_credential() -> None:
    adapter = OpenAIAdapter("fixture-private-marker", "example-model", Decimal(0), Decimal(0))
    assert "fixture-private-marker" not in repr(adapter)


def test_stdio_refuses_excessive_frame_before_tool_dispatch() -> None:
    process = subprocess.run(
        [sys.executable, "-m", "platform_core.mcp_server"],
        input=(b" " * (MAX_STDIN_CHARS + 1)) + b"\n",
        capture_output=True,
        timeout=20,
        check=True,
    )
    assert b"mcp_frame_limit" in process.stderr
    assert process.stdout == b""


@pytest.mark.parametrize("count", [MAX_ROWS, MAX_ROWS + 1])
def test_csv_maximum_rows_and_merge(fixture_config: Path, count: int) -> None:  # noqa: F811
    csv_path = fixture_config.parent / "hub" / "finance.csv"
    csv_path.write_text(
        "entry_id,posted_on,ccy,cost\n"
        + "".join(f"entry-{i},2026-W47,SAR,10\n" for i in range(count)),
        encoding="utf-8",
    )
    _, rows, hub = asyncio.run(runtime_config(fixture_config))
    assert hub
    if count <= MAX_ROWS:
        assert rows["weekly-hub"].operating_cost_halalas == 10_000
        assert len(hub.records["profit_halalas"]["finance-file"]) == MAX_ROWS
    else:
        assert not rows
        assert hub.reports["finance-file"].issues[0].code == "row_or_column_limit"


def test_corrupt_json_blocks_report(fixture_config: Path) -> None:  # noqa: F811
    (fixture_config.parent / "hub" / "marketing.json").write_text("{", encoding="utf-8")
    _, rows, hub = asyncio.run(runtime_config(fixture_config))
    assert not rows and hub and hub.reports["marketing-file"].issues


def test_all_sixteen_real_mcp_tools_and_schemas(fixture_config: Path, tmp_path: Path) -> None:  # noqa: F811
    async def scenario() -> None:
        output = tmp_path / "approved-reports"
        output.mkdir()
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "platform_core.mcp_server",
                "--config",
                str(fixture_config),
                "--report-output",
                str(output),
            ],
        )
        async with Client(params, read_timeout_seconds=25) as client:
            catalog = {tool.name: tool for tool in (await client.list_tools()).tools}
            called: set[str] = set()

            async def check(name: str, args: dict[str, object]) -> dict[str, object]:
                tool = catalog[name]
                Draft202012Validator.check_schema(tool.input_schema)
                Draft202012Validator(tool.input_schema).validate(args)
                result = await client.call_tool(name, args)
                assert not result.is_error and isinstance(result.structured_content, dict), name
                assert tool.output_schema is not None
                Draft202012Validator.check_schema(tool.output_schema)
                Draft202012Validator(tool.output_schema).validate(result.structured_content)
                called.add(name)
                return result.structured_content

            source: dict[str, object] = {"source_id": "weekly-hub"}
            await check("list_agents", {})
            await check("get_agent_info", {"agent_id": "reviewer"})
            await check("list_data_sources", {})
            for name in ["analyze_sales", "analyze_finance", "analyze_marketing"]:
                await check(name, source)
            report = await check("generate_business_report", source)
            review = {
                **source,
                "report": report["report"],
                "sources": report["sources"],
                "claims": [report["operating_result"]],
            }
            assert (await check("review_report", review))["verified"] is True
            assert isinstance(report["operating_result"], dict)
            wrong = {**report["operating_result"], "message": "Causal claim without evidence"}
            rejected = await check("review_report", {**review, "claims": [wrong]})
            assert rejected["verified"] is False
            await check("run_demo", {})
            await check("list_connector_types", {})
            await check("get_source_schema", {"source_id": "sales-sheet"})
            assert (await check("check_data_quality", {}))["ready"] is True
            record = await check("request_approved_report", source)
            report_id = {"report_id": record["report_id"]}
            receipt = await check("export_approved_report", {**report_id, "format": "json"})
            contents = json.loads((output / str(receipt["filename"])).read_bytes())
            assert (
                next(m["value"] for m in contents["metrics"] if m["key"] == "profit_halalas")
                == 430_000
            )
            await check("get_report_status", report_id)
            await check("get_report_review", report_id)
            assert len(catalog) == 16 and called == catalog.keys()

    asyncio.run(scenario())
