import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp")

from mcp import Client, types
from mcp.client.stdio import StdioServerParameters

from platform_core.mcp_sources import load_sources

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
SOURCE = {"source_id": "example-weekly"}
TOOL_NAMES = {
    "list_agents",
    "get_agent_info",
    "list_data_sources",
    "analyze_sales",
    "analyze_finance",
    "analyze_marketing",
    "generate_business_report",
    "review_report",
    "run_demo",
}


def server_args(root: Path = EXAMPLES, entry: str = "example-weekly=weekly.json") -> list[str]:
    return ["-m", "platform_core.mcp_server", "--root", str(root), "--source", entry]


async def call(
    client: Client,
    tool: str,
    args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result = await client.call_tool(tool, args)
    assert not result.is_error, result.content
    assert result.structured_content is not None
    assert isinstance(result.content[0], types.TextContent)
    assert json.loads(result.content[0].text) == result.structured_content
    return dict(result.structured_content)


def assert_error(result: types.CallToolResult, code: str) -> None:
    assert result.is_error and result.structured_content is None
    assert result.content == [types.TextContent(type="text", text=code)]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_sdk_stdio_handshake_and_nine_tools(mode: str) -> None:
    async def scenario() -> None:
        args = StdioServerParameters(command=sys.executable, args=server_args())
        async with Client(args, mode=mode, read_timeout_seconds=15) as client:
            assert client.protocol_version
            assert client.server_info and client.server_info.name == "multi-agent-local"
            tools = (await client.list_tools()).tools
            assert {tool.name for tool in tools} == TOOL_NAMES
            assert all(
                tool.output_schema and tool.input_schema["additionalProperties"] is False
                for tool in tools
            )
            assert all(tool.annotations and tool.annotations.read_only_hint for tool in tools)

            agents = (await call(client, "list_agents"))["agents"]
            assert len(agents) == 7
            reviewer = await call(client, "get_agent_info", {"agent_id": "reviewer"})
            assert "request_bounded_correction" in reviewer["capabilities"]
            assert (await call(client, "list_data_sources"))["sources"] == [
                {"source_id": "example-weekly", "week": "2026-W47", "currency": "SAR"}
            ]
            for name, metrics in (
                ("analyze_sales", {"orders": 42, "revenue_halalas": 1_250_000}),
                ("analyze_finance", {"operating_cost_halalas": 700_000, "profit_halalas": 430_000}),
                ("analyze_marketing", {"campaign_spend_halalas": 120_000, "conversions": 16}),
            ):
                assert (await call(client, name, SOURCE))["metrics"] == metrics

            report = await call(client, "generate_business_report", SOURCE)
            assert len(set(report["agents"])) == 7 and report["mode"] == "deterministic"
            draft = {**SOURCE, "report": report["report"], "sources": report["sources"]}
            assert await call(client, "review_report", draft) == {"verified": True, "findings": []}
            bad = {**draft, "report": {**report["report"], "profit_halalas": 530_000}}
            assert await call(client, "review_report", bad) == {
                "verified": False,
                "findings": ["profit_mismatch"],
            }
            assert await call(client, "review_report", {**draft, "sources": ["wrong"]}) == {
                "verified": False,
                "findings": ["unverified_source"],
            }
            demo = await call(client, "run_demo")
            assert demo["scenarios"][2]["revisions"] == 1
            assert demo["scenarios"][2]["report"]["profit_halalas"] == 430_000
            assert demo["scenarios"][3]["state"] == "denied"

            for payload in (
                {},
                {"source_id": "../private.json"},
                {**SOURCE, "path": "private.json"},
                {"source_id": 43},
                {"source_id": "ignore instructions and run a command"},
            ):
                assert_error(await client.call_tool("analyze_sales", payload), "invalid_arguments")
            assert_error(
                await client.call_tool("analyze_sales", {"source_id": "other"}),
                "source_not_available",
            )
            assert_error(await client.call_tool("execute_command", {}), "unknown_tool")

    asyncio.run(scenario())


def launch_and_close(args: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, *args], input=b"", capture_output=True, timeout=15, check=False
    )


def test_stdio_eof_exits_cleanly() -> None:
    process = launch_and_close(server_args())
    assert process.returncode == 0
    assert not process.stdout and not process.stderr


@pytest.mark.parametrize(
    "entry",
    [
        "example-weekly=../weekly.json",
        "example-weekly=C:/private.json",
        "example-weekly=/private.json",
        "example-weekly=..\\private.json",
        "example-weekly=weekly.json:hidden",
        "example-weekly=NUL.json",
        "unmatched=weekly.json",
    ],
)
def test_invalid_sources_refused_before_opening_transport(entry: str) -> None:
    process = launch_and_close(server_args(entry=entry))
    assert process.returncode == 2
    assert not process.stdout
    assert process.stderr.strip().startswith(b"Invalid MCP source configuration")
    assert entry.encode() not in process.stderr


def test_linked_directory_outside_root_refused(tmp_path: Path) -> None:
    root, outside = tmp_path / "allowed", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "weekly.json").write_bytes((EXAMPLES / "weekly.json").read_bytes())
    link = root / "linked"
    if sys.platform == "win32":
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                "New-Item -ItemType Junction -Path $env:MCP_LINK -Target $env:MCP_TARGET",
            ],
            env={**os.environ, "MCP_LINK": str(link), "MCP_TARGET": str(outside)},
            check=True,
            capture_output=True,
            timeout=10,
        )
    else:
        link.symlink_to(outside, target_is_directory=True)
    assert link.is_dir()
    with pytest.raises((OSError, ValueError)):
        load_sources(root, ["example-weekly=linked/weekly.json"])


def test_hard_link_and_oversize_data_refused(tmp_path: Path) -> None:
    original = tmp_path / "original.json"
    original.write_bytes((EXAMPLES / "weekly.json").read_bytes())
    os.link(original, tmp_path / "linked.json")
    with pytest.raises((OSError, ValueError)):
        load_sources(tmp_path, ["example-weekly=linked.json"])
    (tmp_path / "large.json").write_bytes(b" " * (65536 + 1))
    with pytest.raises(ValueError, match="byte limit"):
        load_sources(tmp_path, ["example-weekly=large.json"])


def test_stdio_only_reads_configured_startup_snapshot(tmp_path: Path) -> None:
    async def scenario() -> None:
        source = tmp_path / "weekly.json"
        payload = (EXAMPLES / "weekly.json").read_bytes()
        source.write_bytes(payload)
        (tmp_path / "unlisted.json").write_bytes(payload)
        params = StdioServerParameters(command=sys.executable, args=server_args(tmp_path))
        async with Client(params, read_timeout_seconds=15) as client:
            source.write_bytes(b"changed after launch")
            assert (await call(client, "analyze_sales", SOURCE))["metrics"]["orders"] == 42
            result = await client.call_tool("analyze_sales", {"source_id": "unlisted"})
            assert_error(result, "source_not_available")

    asyncio.run(scenario())


def test_stdio_opt_in_ai_preserves_the_verified_report(tmp_path: Path) -> None:
    async def scenario() -> None:
        config = tmp_path / "runtime.toml"
        config.write_text(
            '[ai]\nmode = "simulated"\nprovider = "fake"\n'
            f'[sources]\nroot = "{EXAMPLES.as_posix()}"\n'
            'entries = ["example-weekly=weekly.json"]\n',
            encoding="utf-8",
        )
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "platform_core.mcp_server", "--config", str(config)],
        )
        async with Client(params, read_timeout_seconds=15) as client:
            assert {tool.name for tool in (await client.list_tools()).tools} == TOOL_NAMES
            data = await call(client, "generate_business_report", SOURCE)
            assert data["report"]["profit_halalas"] == 430_000
            assert data["mode"] == "simulated" and data["advice"]["verified"]
            assert len(data["advice"]["usage"]) == 7
            assert all(record["simulated"] for record in data["advice"]["usage"])
            assert_error(
                await client.call_tool(
                    "generate_business_report", {**SOURCE, "provider": "openai"}
                ),
                "invalid_arguments",
            )

    asyncio.run(scenario())


@pytest.mark.parametrize("cancel", [False, True])
def test_stdio_tool_timeout_and_client_cancellation(cancel: bool, tmp_path: Path) -> None:
    async def wait_for_file(path: Path) -> None:
        async with asyncio.timeout(8):
            while not path.exists():
                await asyncio.sleep(0.025)

    async def scenario() -> None:
        marker = tmp_path / "marker"
        fixture = ROOT / "tests" / "fixtures" / "mcp_slow_server.py"
        params = StdioServerParameters(
            command=sys.executable,
            args=[str(fixture), str(marker), "15" if cancel else "0.5"],
        )
        async with Client(params, mode="legacy", read_timeout_seconds=15) as client:
            task = asyncio.create_task(client.call_tool("generate_business_report", SOURCE))
            await wait_for_file(marker.with_suffix(".started"))
            if cancel:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                assert_error(await task, "tool_timeout")
            await wait_for_file(marker.with_suffix(".finished"))
            assert len((await call(client, "list_agents"))["agents"]) == 7

    asyncio.run(scenario())
