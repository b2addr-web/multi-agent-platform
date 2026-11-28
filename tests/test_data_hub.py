import asyncio
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import RedirectResponse, Response
from mcp import Client, types
from mcp.client.stdio import StdioServerParameters
from mcp.server import MCPServer
from openpyxl import load_workbook  # type: ignore[import-untyped]

from examples.build_hub_demo import build
from platform_core.agents import agent_names
from platform_core.ai_config import runtime_config
from platform_core.business import (
    WEEKLY_OBJECTIVE,
    ReportingWorker,
    SyntheticSource,
    business_registry,
)
from platform_core.contracts import TaskRequest
from platform_core.data_connectors import Context, default_registry
from platform_core.data_hub import load_hub
from platform_core.data_schema import Domain, HubError, HubSettings, SourceSpec, Tabular, tabular
from platform_core.providers import FakeProvider
from platform_core.workflow import Finding, Principal, State, WorkflowEngine

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples"


@pytest.fixture
def fixture_config(tmp_path: Path) -> Path:
    root = tmp_path / "hub"
    build(root)
    path = tmp_path / "hub.toml"
    shutil.copyfile(EXAMPLE / "hub.toml", path)
    for name in ("finance.csv", "marketing.json"):
        shutil.copyfile(EXAMPLE / "hub" / name, root / name)
    return path


def test_mixed_sources_via_cli_and_correction(fixture_config: Path) -> None:
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "platform_core.cli",
            "weekly",
            "--config",
            str(fixture_config),
            "--source",
            "weekly-hub",
        ],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1256"},
        timeout=25,
        check=True,
    )
    assert process.stdout.isascii()
    payload = json.loads(process.stdout)
    assert payload["agents"] == list(agent_names())
    assert payload["report"]["orders"] == 42
    assert payload["report"]["profit_halalas"] == 430_000
    assert payload["operating_result"]["code"] == "positive_profit"
    assert payload["operating_result"]["message_ar"].startswith("تجاوزت الإيرادات")
    assert payload["sources"] == ["finance-file", "marketing-file", "sales-sheet"]
    assert payload["lineage"]["profit_halalas"] == {
        "sales-sheet": [1, 2],
        "finance-file": [1, 2],
        "marketing-file": [1],
    }

    async def scenario() -> None:
        _, rows, hub = await runtime_config(fixture_config)
        assert hub and hub.row
        principal = Principal("test", "operator", frozenset(agent_names()))
        registry = business_registry(
            FakeProvider(),
            reporting=ReportingWorker(inject_error=True),
            source=SyntheticSource({"test": rows["weekly-hub"]}),
        )
        engine = WorkflowEngine(registry)
        request = TaskRequest(tenant_id="test", requested_by="operator", objective=WEEKLY_OBJECTIVE)
        result = await engine.advance(principal, engine.submit(principal, request, "hub"))
        assert result.state == State.SUCCEEDED and result.report
        assert result.report.output["profit_halalas"] == 430_000
        assert any(Finding.PROFIT in event.findings for event in result.events)
        assert sum(event.code == "revision_requested" for event in result.events) == 1
        assert result.report.sources == payload["sources"]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("record", "code"),
    [
        ("fin-2,2026-11-22,SAR,", "missing_value"),
        ("fin-2,2026-11-22,USD,300000", "invalid_currency"),
        ("fin-2,2026-02-30,SAR,300000", "invalid_date"),
        ("fin-2,2026-11-24,SAR,300000", "outside_report_week"),
        ("fin-2,2026-11-22,SAR,300.5", "invalid_integer"),
        ("fin-1,2026-11-22,SAR,300000", "duplicate_record"),
    ],
)
def test_invalid_records_are_reported_without_writes(
    fixture_config: Path,
    record: str,
    code: str,
) -> None:
    finance = fixture_config.parent / "hub" / "finance.csv"
    content = f"entry_id,posted_on,ccy,cost\nfin-1,2026-11-16,SAR,400000\n{record}\n".encode()
    finance.write_bytes(content)
    _, rows, hub = asyncio.run(runtime_config(fixture_config))
    assert hub and not rows
    assert any(issue.code == code for issue in hub.reports["finance-file"].issues)
    assert finance.read_bytes() == content


def test_mapping_suggestions_require_confirmation(tmp_path: Path) -> None:
    (tmp_path / "data.csv").write_text(
        "id,week,ccy,order_count,sales_halalas\nx,2026-W47,SAR,5,1000\n",
        encoding="utf-8",
    )
    spec = SourceSpec(id="sales", kind="csv", domain=Domain.SALES, path="data.csv")
    settings = HubSettings(id="merge", week="2026-W47", sources=[spec])
    result = asyncio.run(load_hub(settings, tmp_path))
    assert result.row is None
    assert result.reports["sales"].suggestions["orders"] == "order_count"
    assert result.reports["sales"].issue_count == 5


def test_registered_connector_detects_duplicates_across_sources_even_in_invalid_rows(
    tmp_path: Path,
) -> None:
    async def synthetic(ctx: Context, spec: SourceSpec) -> Tabular:
        return tabular(
            [
                {
                    "record_id": "same",
                    "date": "2026-W47",
                    "currency": "SAR",
                    "operating_cost_halalas": None if spec.id == "second" else 700_000,
                }
            ]
        )

    registry = default_registry()
    registry.add("custom", synthetic)
    specs = [
        SourceSpec(id=name, kind="custom", domain=Domain.FINANCE) for name in ("first", "second")
    ]
    result = asyncio.run(
        load_hub(
            HubSettings(id="merge", week="2026-W47", sources=specs),
            tmp_path,
            registry,
        )
    )
    assert result.row is None
    assert {issue.code for issue in result.reports["first"].issues} == {"duplicate_record"}
    assert {issue.code for issue in result.reports["second"].issues} == {
        "missing_value",
        "duplicate_record",
    }


def test_postgres_refuses_nonloopback_before_opening_connection(tmp_path: Path) -> None:
    ctx = Context(tmp_path, frozenset(), 2)
    spec = SourceSpec(
        id="pg",
        kind="postgres",
        domain=Domain.FINANCE,
        pg_host="192.168.1.50",
        pg_database="test",
        table="finance",
    )
    with pytest.raises(HubError, match="postgres_requires_loopback_database"):
        asyncio.run(default_registry().read(ctx, spec))


def test_sqlite_reads_copy_and_rejects_injected_identifiers(fixture_config: Path) -> None:
    root = fixture_config.parent / "hub"
    path = root / "demo.sqlite"
    before = hashlib.sha256(path.read_bytes()).digest()
    source = SourceSpec(
        id="finance-db", kind="sqlite", domain=Domain.FINANCE, path=path.name, table="finance"
    )
    ctx = Context(root, frozenset(), 4)
    registry = default_registry()
    read = asyncio.run(registry.read(ctx, source))
    assert read.rows[0]["operating_cost_halalas"] == 700_000
    with pytest.raises(HubError, match="invalid_sql_identifier"):
        asyncio.run(registry.read(ctx, source.model_copy(update={"table": "finance; DELETE"})))
    assert hashlib.sha256(path.read_bytes()).digest() == before
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE VIEW indirect AS SELECT * FROM finance")
    with pytest.raises(HubError, match="sql_table_not_available"):
        asyncio.run(registry.read(ctx, source.model_copy(update={"table": "indirect"})))


@pytest.mark.parametrize("attack", ["formula", "zip-bomb", "external"])
def test_excel_refuses_active_or_oversized_workbooks(fixture_config: Path, attack: str) -> None:
    root = fixture_config.parent / "hub"
    path = root / "sales.xlsx"
    if attack == "formula":
        workbook = load_workbook(path)
        workbook["Sales"]["E2"] = "=SUM(1,2)"
        workbook.save(path)
        workbook.close()
    elif attack == "external":
        with ZipFile(path, "a") as zip_file:
            zip_file.writestr(
                "xl/worksheets/_rels/sheet1.xml.rels",
                '<Relationships><Relationship TargetMode="External" '
                'Target="https://example.invalid"/></Relationships>',
            )
    else:
        with ZipFile(path, "w", compression=ZIP_DEFLATED) as zip_file:
            zip_file.writestr("xl/worksheets/sheet1.xml", b"A" * (4 * 1024 * 1024 + 1))
    _, rows, hub = asyncio.run(runtime_config(fixture_config))
    assert hub and not rows
    assert hub.reports["sales-sheet"].issues[0].code in {
        "xlsx_active_or_external_content",
        "xlsx_archive_limit",
    }


@contextmanager
def listen(app: Any) -> Iterator[str]:
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="critical", lifespan="on"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 8
            while not server.started and worker.is_alive() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert server.started
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            worker.join(8)
            assert not worker.is_alive()


def test_rest_get_local_allowlisted_rejects_redirect_and_large_response(tmp_path: Path) -> None:
    app = FastAPI()

    @app.get("/rows")
    async def get_rows() -> dict[str, list[dict[str, str | int]]]:
        return {
            "rows": [
                {
                    "record_id": "r",
                    "date": "2026-W47",
                    "currency": "SAR",
                    "orders": 3,
                    "revenue_halalas": 1500,
                }
            ]
        }

    @app.get("/redirect")
    async def redirect() -> RedirectResponse:
        return RedirectResponse("/rows")

    @app.get("/large")
    async def large() -> Response:
        return Response(content=b" " * (512 * 1024 + 1))

    with listen(app) as origin:
        ctx = Context(tmp_path, frozenset({origin}), 4)
        registry = default_registry()
        spec = SourceSpec(id="rest", kind="rest", domain=Domain.SALES, url=f"{origin}/rows")
        assert asyncio.run(registry.read(ctx, spec)).rows[0]["orders"] == 3
        for path, code in (("redirect", "rest_response_rejected"), ("large", "network_byte_limit")):
            with pytest.raises(HubError, match=code):
                asyncio.run(registry.read(ctx, spec.model_copy(update={"url": f"{origin}/{path}"})))


def test_external_mcp_real_server_permits_only_configured_read_tool(tmp_path: Path) -> None:
    server = MCPServer("external-fixture")
    called: list[str] = []

    @server.tool(annotations=types.ToolAnnotations(read_only_hint=True))
    def rows() -> dict[str, list[dict[str, str]]]:
        called.append("read")
        return {"rows": [{"record_id": "m1", "date": "2026-W47", "currency": "SAR"}]}

    @server.tool()
    def mutation() -> dict[str, str]:
        called.append("write")
        return {"unexpected": "write"}

    with listen(server.streamable_http_app()) as origin:
        ctx = Context(tmp_path, frozenset({origin}), 5)
        spec = SourceSpec(
            id="upstream", kind="mcp", domain=Domain.MARKETING, url=f"{origin}/mcp", tool="rows"
        )
        registry = default_registry()
        assert asyncio.run(registry.read(ctx, spec)).rows[0]["record_id"] == "m1"
        with pytest.raises(HubError, match="mcp_requires_read_only_tool"):
            asyncio.run(registry.read(ctx, spec.model_copy(update={"tool": "mutation"})))
        assert called == ["read"]


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/meta",
        "http://192.168.1.1/rows",
        "http://localhost:1234/data",
        "http://127.0.0.1:1234/rows?secret=value",
        "http://x@127.0.0.1:1234/rows",
    ],
)
def test_network_validation_denies_unapproved_addresses(tmp_path: Path, url: str) -> None:
    ctx = Context(tmp_path, frozenset({url.rsplit("/", 1)[0]}), 2)
    spec = SourceSpec(id="blocked", kind="rest", domain=Domain.SALES, url=url)
    with pytest.raises(HubError, match="endpoint_denied"):
        asyncio.run(default_registry().read(ctx, spec))


def test_hub_mcp_stdio_quality_and_report(fixture_config: Path) -> None:
    async def scenario() -> None:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "platform_core.mcp_server", "--config", str(fixture_config)],
            env={key: value for key, value in os.environ.items() if key == "SYSTEMROOT"},
        )
        async with Client(params, read_timeout_seconds=20) as client:
            names = {tool.name for tool in (await client.list_tools()).tools}
            assert len(names) == 12
            assert {"list_connector_types", "check_data_quality", "get_source_schema"} <= names
            report = await client.call_tool("generate_business_report", {"source_id": "weekly-hub"})
            assert not report.is_error and report.structured_content
            body = report.structured_content
            review = await client.call_tool(
                "review_report",
                {
                    "source_id": "weekly-hub",
                    "report": body["report"],
                    "sources": body["sources"],
                },
            )
            assert review.structured_content == {"verified": True, "findings": []}
            assert body["report"]["profit_halalas"] == 430_000
            quality = await client.call_tool("check_data_quality", {})
            assert quality.structured_content and quality.structured_content["ready"]
            rejected = await client.call_tool(
                "get_source_schema",
                {"source_id": "sales-sheet", "path": "unauthorized"},
            )
            assert rejected.is_error

    asyncio.run(scenario())
