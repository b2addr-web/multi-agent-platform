import asyncio
import json
import sys
from datetime import date
from pathlib import Path
from threading import Event
from uuid import UUID

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_data_hub import fixture_config  # noqa: F401

from platform_core.bi_agent import (
    BIArguments,
    BIProject,
    BIReceiptRef,
    PowerBIAgent,
    project_files,
    review_week,
    verify_payloads,
)
from platform_core.bi_analysis import forecast, independent_totals, measures, trends
from platform_core.bi_data import (
    INPUTS,
    SALES_CONTROL,
    BIError,
    Dataset,
    Row,
    csv_text,
    days,
    load_dataset,
    write_demo,
)
from platform_core.bi_native import MODEL, PAGE_NAMES, REPORT
from platform_core.cli import read_weekly_row
from platform_core.json_input import load_json
from platform_core.mcp_sources import load_sources
from platform_core.report_document import Language

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def input_root(tmp_path: Path) -> Path:
    root = tmp_path / "input"
    root.mkdir()
    inputs = {
        "Product": "ProductID,Product,Category\n1,Synthetic product,Category A\n",
        "Customer": "CustomerID,Segment\n1,Existing\n",
        "Branch": "BranchID,Branch,Region\n1,Branch 1,East\n",
        "Campaign": "CampaignID,Campaign,Channel\n1,Trial,Search\n",
        "Sales": (
            "OrderID,Date,ProductID,CustomerID,BranchID,Units,Gross,Discount,Refund,COGS\n"
            "1,2025-01-01,1,1,1,1,1000,100,200,400\n"
            "2,2025-01-02,1,1,1,2,500,0,0,300\n"
        ),
        "Expense": "Date,BranchID,Operating\n2025-01-01,1,300\n2025-01-02,1,300\n",
        "Budget": "Date,BranchID,RevenueTarget\n2025-01-01,1,750\n2025-01-02,1,850\n",
        "Marketing": (
            "Date,CampaignID,Spend,AttributedRevenue,Acquired\n"
            "2025-01-01,1,100,300,2\n2025-01-02,1,200,400,0\n"
        ),
        "SalesControl": "Date,ExpectedOrders\n2025-01-01,1\n2025-01-02,1\n",
    }
    for name, payload in inputs.items():
        (root / f"{name}.csv").write_text(payload, encoding="utf-8")
    return root


def test_financial_grain_and_evidence(input_root: Path) -> None:
    data = load_dataset(input_root)
    result = independent_totals(data)
    assert result == {
        "revenue_minor": 1200,
        "cogs_minor": 700,
        "gross_profit_minor": 500,
        "orders": 2,
        "total_cost_minor": 1600,
        "net_profit_minor": -400,
    }
    assert "ISCROSSFILTERED(Branch)" in measures(data)["Total Cost"].dax
    analysis = trends(data)
    assert analysis["budget_variance_minor"] == {"2025-01": -400}
    assert analysis["campaign"] == {
        1: {
            "spend_minor": 300,
            "attributed_minor": 700,
            "acquired": 2,
            "roas": 2.3333,
            "cac_minor": 150,
        }
    }
    assert analysis["product_abc"] == [(1, 1200, 500, "A")]
    assert forecast(data)["status"] == "insufficient_contiguous_history"
    assert "YoY Growth" not in measures(data)
    (input_root / "Expense.csv").write_text("Date,BranchID,Operating\n2025-01-01,1,300\n")
    incomplete = load_dataset(input_root)
    assert "Total Cost" not in measures(incomplete)
    assert "net_profit_minor" not in independent_totals(incomplete)


@pytest.mark.parametrize(
    ("old", "replacement", "reason"),
    (
        ("2,2025-01-02", "1,2025-01-02", "duplicate_grain_key"),
        ("1,2,500", "1,2,", "missing_or_padded_value"),
        ("2025-01-02,1,1", "2025-01-02,99,1", "invalid_foreign_key"),
        ("500,0,0,300", "500,600,0,300", "invalid_sales_money_or_units"),
        ("2025-01-02", "2025-02-31", "invalid_csv_value"),
        ("500,0,0,300", "1e2,0,0,300", "invalid_unsigned_integer"),
    ),
)
def test_refuses_dirty_csv(input_root: Path, old: str, replacement: str, reason: str) -> None:
    file = input_root / "Sales.csv"
    file.write_text(file.read_text().replace(old, replacement), encoding="utf-8")
    with pytest.raises(BIError, match=reason):
        load_dataset(input_root)


def test_forecast_known_seasonal_process() -> None:
    # Closed-form process independent of the production demo. Daily revenue follows the month.
    calendar = tuple(days(date(2023, 1, 1), date(2024, 12, 31)))
    # Pick month totals in advance and assign all of the amount to the first day.
    sales = tuple(
        (i, day.isoformat(), 1, 1, 1, 1, day.month * 100 if day.day == 1 else 0, 0, 0, 0)
        for i, day in enumerate(calendar, 1)
    )
    control = {day.isoformat(): 1 for day in calendar}
    result = forecast(Dataset({"Sales": sales}, control), 12)
    assert result["status"] == "available"
    assert result["backtest_mae_minor"] == 0
    assert result["points"][-1] == {
        "month": "2025-12",
        "estimate_minor": 1200,
        "lower_minor": 1200,
        "upper_minor": 1200,
    }
    broken = Dataset({"Sales": sales[1:]}, control)
    assert forecast(broken)["status"] == "insufficient_contiguous_history"
    with pytest.raises(BIError, match="forecast_horizon_limit"):
        forecast(broken, 13)


def test_large_demo_uses_independent_controls(tmp_path: Path) -> None:
    inputs = tmp_path / "synthetic"
    write_demo(inputs)
    data = load_dataset(inputs)
    assert data.counts["Sales"] == 108_212 and data.counts["Calendar"] == 731
    analysis = trends(data)
    assert "MoM Growth" in measures(data) and "YoY Growth" in measures(data)
    assert "Customer Retention" in measures(data)
    assert ("2025-08-15",) == tuple(row[0] for row in analysis["anomalies"][:1])  # type: ignore[index]
    assert independent_totals(data)["revenue_minor"] == 2_251_838_915
    assert forecast(data)["status"] == "available"


def test_reported_expense_deletion_never_reconciles_incomplete_week(tmp_path: Path) -> None:
    root = tmp_path / "weekly"
    write_demo(root)
    full = load_dataset(root)
    original = asyncio.run(review_week(full))
    assert (original["week"], original["profit_minor"]) == ("2025-W52", 5_037_064)

    expense = root / "Expense.csv"
    contents = expense.read_bytes()
    deleted = b"2025-12-28,1,120000\n"
    assert contents.count(deleted) == 1
    expense.write_bytes(contents.replace(deleted, b""))
    incomplete = load_dataset(root)
    revised = asyncio.run(review_week(incomplete))
    assert revised["week"] == "2025-W51"
    assert revised["latest_candidate_week"] == "2025-W52"
    assert revised["alternative_week"] == "2025-W51"
    assert revised["period_issues"] == [
        {
            "source": "Expense",
            "date": "2025-12-28",
            "reason": "missing_keys",
            "missing_ids": [1],
            "missing_count": 1,
        }
    ]
    assert revised["profit_minor"] != 5_157_064
    assert "Net Profit" not in measures(incomplete)
    assert "net_profit_minor" not in independent_totals(incomplete)


@pytest.fixture
def full_week(input_root: Path) -> Path:
    model = load_dataset(input_root)
    for table, row in (
        ("Branch", (2, "Branch 2", "West")),
        ("Campaign", (2, "Campaign 2", "Social")),
    ):
        (input_root / f"{table}.csv").write_bytes(
            csv_text(INPUTS[table], iter((*model.rows[table], row))).encode()
        )
    span = [day.isoformat() for day in days(date(2025, 12, 22), date(2025, 12, 28))]
    (input_root / "SalesControl.csv").write_bytes(
        csv_text(SALES_CONTROL, ((day, 1) for day in span)).encode()
    )
    raw: dict[str, list[Row]] = {
        "Sales": [(i, day, 1, 1, 1, 1, 1000, 0, 0, 200) for i, day in enumerate(span, 1)],
        "Expense": [(day, key, 100) for day in span for key in (1, 2)],
        "Budget": [(day, key, 800) for day in span for key in (1, 2)],
        "Marketing": [(day, key, 50, 100, 1) for day in span for key in (1, 2)],
    }
    for name, rows in raw.items():
        (input_root / f"{name}.csv").write_bytes(csv_text(INPUTS[name], iter(rows)).encode())
    return input_root


@pytest.mark.parametrize("table", ["Expense", "Marketing", "Budget"])
def test_financial_completeness_by_entity_and_day(full_week: Path, table: str) -> None:
    data = load_dataset(full_week)
    intact = asyncio.run(review_week(data))
    assert (intact["week"], intact["profit_minor"]) == ("2025-W52", 3500)
    file = full_week / f"{table}.csv"
    contents = file.read_bytes().splitlines(keepends=True)
    assert contents[-1].startswith(b"2025-12-28,2,")
    file.write_bytes(b"".join(contents[:-1]))
    incomplete = load_dataset(full_week)
    review = asyncio.run(review_week(incomplete))
    catalog = measures(incomplete)
    assert {
        "Gross Profit",
        "Total Revenue",
        "Cost of Goods",
        "Average Order Value",
    } <= catalog.keys()
    assert ("Budget Variance" in catalog) == (table != "Budget")
    assert ("Budget Revenue" in catalog) == (table != "Budget")
    assert ("Campaign Spend" in catalog) == (table != "Marketing")
    assert ("ROAS" in catalog) == (table != "Marketing")
    assert ("Customer Acquisition Cost" in catalog) == (table != "Marketing")
    assert bool(trends(incomplete)["campaign"]) == (table != "Marketing")
    assert (trends(incomplete)["budget_variance_minor"] is not None) == (table != "Budget")
    for name in ("Total Cost", "Net Profit", "Profit Margin"):
        assert (name in catalog) == (table == "Budget")
    if table == "Budget":
        assert review["profit_minor"] == intact["profit_minor"]
        assert review["budget_issues"]
    else:
        assert review["status"] == "insufficient_common_week" and "profit_minor" not in review
        assert review["period_issues"]


def test_missing_order_is_distinct_from_confirmed_zero_and_unknown(full_week: Path) -> None:
    sales = full_week / "Sales.csv"
    records = sales.read_bytes().splitlines(keepends=True)
    sales.write_bytes(b"".join(records[:-1]))
    incomplete = load_dataset(full_week)
    rejected = asyncio.run(review_week(incomplete))
    assert rejected["period_issues"] == [
        {
            "source": "Sales",
            "date": "2025-12-28",
            "reason": "order_count_mismatch",
            "expected_orders": 1,
            "observed_orders": 0,
        }
    ]
    assert "profit_minor" not in rejected and not independent_totals(incomplete)
    assert list(measures(incomplete)) == ["Validated Rows"]
    control = full_week / "SalesControl.csv"
    control.write_bytes(control.read_bytes().replace(b"2025-12-28,1", b"2025-12-28,0"))
    confirmed = load_dataset(full_week)
    assert asyncio.run(review_week(confirmed))["profit_minor"] == 2700
    assert independent_totals(confirmed)["orders"] == 6
    assert "SelectedDays > 0" in measures(confirmed)["Sales Orders"].dax
    control.unlink()
    unknown = load_dataset(full_week)
    review = asyncio.run(review_week(unknown))
    assert review["status"] == "insufficient_common_week" and "profit_minor" not in review
    assert isinstance(review["period_issues"], list)
    assert all(issue["reason"] == "unknown_expectation" for issue in review["period_issues"])


def test_missing_order_among_other_same_day_orders_still_blocks_week(full_week: Path) -> None:
    file = full_week / "SalesControl.csv"
    file.write_bytes(file.read_bytes().replace(b"2025-12-28,1", b"2025-12-28,2"))
    model = load_dataset(full_week)
    report = asyncio.run(review_week(model))
    assert report["status"] == "insufficient_common_week"
    assert report["period_issues"] == [
        {
            "source": "Sales",
            "date": "2025-12-28",
            "reason": "order_count_mismatch",
            "expected_orders": 2,
            "observed_orders": 1,
        }
    ]


def test_cancelled_bi_render_cannot_requeue_or_publish(
    input_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = PowerBIAgent(load_dataset(input_root), tmp_path)
    entered, release = Event(), Event()
    original = PowerBIAgent._prepare

    def delayed(
        self: PowerBIAgent, language: Language, reconciliation: dict[str, object]
    ) -> dict[str, bytes]:
        entered.set()
        assert release.wait(5)
        return original(self, language, reconciliation)

    monkeypatch.setattr(PowerBIAgent, "_prepare", delayed)

    async def scenario() -> None:
        task = asyncio.create_task(agent.generate_powerbi_project(BIProject()))
        try:
            assert await asyncio.to_thread(entered.wait, 3)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            with pytest.raises(BIError, match="powerbi_worker_busy"):
                await agent.generate_dax_measures(BIArguments())
        finally:
            release.set()
        async with asyncio.timeout(5):
            while agent._worker_busy:
                await asyncio.sleep(0.01)
        assert not tuple(path for path in tmp_path.iterdir() if path.name != "input")
        assert (await agent.generate_dax_measures(BIArguments())).result["measures"]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "filename, row",
    [
        ("Expense.csv", b"2025-12-28,2,999\n"),
        ("Marketing.csv", b"2025-12-28,2,999,100,1\n"),
        ("Budget.csv", b"2025-12-28,2,999\n"),
    ],
)
def test_conflicting_financial_grain_is_rejected(
    full_week: Path, filename: str, row: bytes
) -> None:
    source = full_week / filename
    source.write_bytes(source.read_bytes() + row)
    with pytest.raises(BIError, match="duplicate_grain_key"):
        load_dataset(full_week)


def test_financial_scope_keeps_shared_filters_and_blocks_incomparable_grains(
    full_week: Path,
) -> None:
    data = load_dataset(full_week)
    formulas = {key: measure.dax for key, measure in measures(data).items()}
    for expression in (
        "ISCROSSFILTERED(Product)",
        "ISCROSSFILTERED(Customer)",
        "ISFILTERED(Sales)",
    ):
        assert expression in formulas["Total Cost"] and expression in formulas["Budget Revenue"]
    for expression in (
        "ISCROSSFILTERED(Branch)",
        "ISCROSSFILTERED(Campaign)",
        "ISFILTERED(Expense)",
        "ISFILTERED(Marketing)",
    ):
        assert expression in formulas["Total Cost"] and expression not in formulas["Budget Revenue"]
    assert "ISFILTERED(Budget)" in formulas["Budget Revenue"]
    assert "ISFILTERED(Calendar)" not in formulas["Total Cost"]
    assert "NOT ISBLANK([Total Cost])" in formulas["Net Profit"]
    assert "DIVIDE([Net Profit], [Total Revenue])" == formulas["Profit Margin"]
    assert "ISFILTERED" not in formulas["Gross Profit"]
    assert sum(int(row[1]) for row in data.rows["Quality"]) == sum(
        value for table, value in data.counts.items() if table != "Quality"
    )


def test_native_generation_and_tamper_rejection(input_root: Path, tmp_path: Path) -> None:
    model = load_dataset(input_root)
    files = project_files(model, Language.AR)
    verify_payloads(files, model)
    assert len([name for name in files if name.endswith("/page.json")]) == len(PAGE_NAMES)
    slicers = [
        json.loads(blob)["visual"]
        for name, blob in files.items()
        if name.endswith("/visual.json") and json.loads(blob)["visual"]["visualType"] == "slicer"
    ]
    assert (
        sum(
            visual["query"]["queryState"]["Values"]["projections"][0]["queryRef"]
            == "Calendar.YearMonth"
            for visual in slicers
        )
        == 6
    )
    charts = {
        visual["query"]["queryState"]["Category"]["projections"][0]["queryRef"]: visual
        for name, blob in files.items()
        if name.endswith("/visual.json")
        for visual in [json.loads(blob)["visual"]]
        if visual["visualType"].endswith("Chart")
    }
    assert charts["Product.Product"]["visualType"] == "clusteredBarChart"
    assert [
        item["queryRef"]
        for item in charts["Customer.Segment"]["query"]["queryState"]["Y"]["projections"]
    ] == ["Sales.Active Customers"]
    assert any(
        "الأداء المالي" in blob.decode()
        for name, blob in files.items()
        if name.endswith("/page.json")
    )
    partition = files[f"{MODEL}/definition/tables/Sales.tmdl"]
    assert b"Web.Contents" not in partition and b"File.Contents" not in partition
    assert b"Compression.GZip" in partition
    assert files[f"{REPORT}/definition.pbir"].decode().find(f"../{MODEL}") > 0

    async def scenario() -> None:
        bi = PowerBIAgent(model, tmp_path)
        result = (await bi.generate_powerbi_project(BIProject(language=Language.AR))).result
        assert result["verified_static"] is True
        project_id = UUID(str(result["project_id"]))
        args = BIReceiptRef(project_id=project_id)
        assert (await bi.review_powerbi_project(args)).result["verified_static"] is True
        path = tmp_path / project_id.hex / MODEL / "definition/tables/Sales.tmdl"
        path.write_bytes(path.read_bytes().replace(b"DISTINCTCOUNT", b"COUNT", 1))
        assert (await bi.review_powerbi_project(args)).result["verified_static"] is False

    asyncio.run(scenario())


def test_duplicate_json_keys_denied_across_input_boundaries(tmp_path: Path) -> None:
    source = tmp_path / "weekly.json"
    original = (ROOT / "examples" / "weekly.json").read_bytes()
    record = json.loads(original)
    key = record["source_id"]
    repeated = original.rsplit(b"}", 1)[0] + b', "orders": 0}'
    source.write_bytes(repeated)
    with pytest.raises(ValueError, match="duplicate_json_key"):
        read_weekly_row(source)
    with pytest.raises(ValueError, match="duplicate_json_key"):
        load_sources(tmp_path, [f"{key}=weekly.json"])
    with pytest.raises(ValueError, match="duplicate_json_key"):
        load_json('{"nested":{"key":1,"key":1}}')


def test_real_stdio_exposes_twenty_three_tools_and_scopes_writes(
    input_root: Path,
    tmp_path: Path,
    fixture_config: Path,  # noqa: F811
) -> None:
    output = tmp_path / "output"
    output.mkdir()

    async def scenario() -> None:
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "platform_core.mcp_server",
                "--config",
                str(fixture_config),
                "--report-output",
                str(output),
                "--powerbi-data",
                str(input_root),
                "--powerbi-output",
                str(output),
            ],
        )
        async with Client(params, read_timeout_seconds=25) as session:
            names = {tool.name for tool in (await session.list_tools()).tools}
            assert len(names) == 23 and "generate_business_report" in names
            agents = await session.call_tool("list_agents", {})
            assert agents.structured_content and len(agents.structured_content["agents"]) == 8
            details = await session.call_tool("get_agent_info", {"agent_id": "power_bi"})
            assert (
                details.structured_content and details.structured_content["agent_id"] == "power_bi"
            )
            schema = await session.call_tool("inspect_data_model", {})
            assert (
                schema.structured_content
                and len(schema.structured_content["result"]["relationships"]) == 10
            )
            equations = await session.call_tool("generate_dax_measures", {})
            assert equations.structured_content
            validated = await session.call_tool(
                "validate_dax_measures",
                {"measures": equations.structured_content["result"]["measures"]},
            )
            assert (
                validated.structured_content and validated.structured_content["result"]["verified"]
            )
            analysis = await session.call_tool("analyze_business_trends", {})
            assert analysis.structured_content and analysis.structured_content["result"][
                "budget_variance_minor"
            ] == {"2025-01": -400}
            prediction = await session.call_tool("forecast_business_performance", {"months": 3})
            assert (
                prediction.structured_content
                and prediction.structured_content["result"]["status"]
                == "insufficient_contiguous_history"
            )
            response = await session.call_tool("generate_powerbi_project", {"language": "ar"})
            assert response.structured_content and not response.is_error
            project = response.structured_content["result"]
            assert (output / project["folder"] / project["entry"]).is_file()
            checked = await session.call_tool(
                "review_powerbi_project", {"project_id": project["project_id"]}
            )
            assert (
                checked.structured_content
                and checked.structured_content["result"]["verified_static"]
            )
            blocked = await session.call_tool("generate_powerbi_project", {"path": "../outside"})
            assert blocked.is_error
            bad_dax = await session.call_tool(
                "validate_dax_measures", {"measures": {"Net Profit": "SUM(Sales[Gross])"}}
            )
            assert (
                bad_dax.structured_content and not bad_dax.structured_content["result"]["verified"]
            )

    asyncio.run(scenario())


def test_stdio_duplicate_method_does_not_dispatch() -> None:
    async def scenario() -> None:
        child = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "platform_core.mcp_server",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        assert child.stdin is not None and child.stdout is not None and child.stderr is not None
        requests = (
            b'{"jsonrpc":"2.0","id":88,"method":"ping","method":"initialize"}\n'
            b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"bi-regression","version":"1"}}}\n'
        )
        try:
            child.stdin.write(requests)
            await child.stdin.drain()
            async with asyncio.timeout(25):
                response = json.loads(await child.stdout.readline())
                assert response["id"] == 1 and "result" in response
                assert b"mcp_invalid_json_frame" in await child.stderr.readline()
        finally:
            child.stdin.close()
            await asyncio.wait_for(child.wait(), 15)

    asyncio.run(scenario())
