import asyncio
import json
import os
import subprocess
import sys
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Event
from uuid import uuid4
from zipfile import ZipFile

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from openpyxl import load_workbook  # type: ignore[import-untyped]
from test_data_hub import fixture_config  # noqa: F401

from platform_core.ai_config import runtime_config
from platform_core.mcp_server import LocalTools, SourceArguments
from platform_core.report_document import (
    KEYS,
    Approved,
    Format,
    Language,
    ReportError,
    Theme,
    approved_snapshot,
    document,
)
from platform_core.report_render import render
from platform_core.report_service import ReportCatalog
from platform_core.report_storage import OutputDirectory
from platform_core.report_verify import verify


@pytest.fixture
def approved() -> Approved:
    return Approved(
        uuid4(),
        "2026-W47",
        (42, 840_000, 310_000, 100_000, 430_000, 12),
        ("finance-file", "marketing-file", "sales-sheet"),
        (
            ("orders", "sales-sheet", 2),
            ("revenue_halalas", "sales-sheet", 2),
            ("operating_cost_halalas", "finance-file", 2),
            ("campaign_spend_halalas", "marketing-file", 1),
            ("profit_halalas", "sales-sheet", 2),
            ("conversions", "marketing-file", 1),
        ),
    )


@pytest.mark.parametrize("fmt", list(Format))
@pytest.mark.parametrize("language", list(Language))
def test_round_trip(approved: Approved, fmt: Format, language: Language) -> None:
    doc = document(approved, language)
    payload = render(doc, fmt, Theme())
    verify(payload, fmt, doc)
    wrong = document(
        replace(approved, metrics=(42, 840_000, 310_000, 100_000, 420_000, 12)), language
    )
    with pytest.raises(ReportError, match="export_verification_failed"):
        verify(payload, fmt, wrong)


@pytest.mark.parametrize("fmt", [Format.PDF, Format.EXCEL, Format.POWERPOINT])
def test_arabic_negative_profit_and_zero_conversion(approved: Approved, fmt: Format) -> None:
    loss = replace(approved, metrics=(1, 200_010, 400_015, 5_030, -205_035, 0))
    doc = document(loss, Language.AR)
    payload = render(doc, fmt, Theme())
    verify(payload, fmt, doc)


def test_pdf_paginated_evidence_with_long_ids(approved: Approved) -> None:
    sources = tuple(f"{'w' * 46}{i:02}" for i in range(12))
    evidence = tuple((key, source, 2) for key in KEYS for source in sources)
    doc = document(replace(approved, sources=sources, evidence=evidence), Language.AR)
    verify(render(doc, Format.PDF, Theme()), Format.PDF, doc)


def test_formula_injection_refused(approved: Approved) -> None:
    doc = document(approved, Language.EN)
    book = load_workbook(BytesIO(render(doc, Format.EXCEL, Theme())))
    book["Overview"]["A5"] = '=HYPERLINK("https://example.invalid","Orders")'
    stream = BytesIO()
    book.save(stream)
    book.close()
    with pytest.raises(ReportError, match="export_verification_failed"):
        verify(stream.getvalue(), Format.EXCEL, doc)


def test_external_office_relationship_refused(approved: Approved) -> None:
    doc = document(approved, Language.EN)
    stream = BytesIO()
    with (
        ZipFile(BytesIO(render(doc, Format.POWERPOINT, Theme()))) as source,
        ZipFile(stream, "w") as changed,
    ):
        for name in source.namelist():
            payload = source.read(name)
            if name == "ppt/slides/_rels/slide1.xml.rels":
                payload = payload.replace(
                    b"</Relationships>",
                    (
                        b'<Relationship Id="rId999" Type="external" TargetMode="External" '
                        b'Target="https://example.invalid/"/>'
                        b"</Relationships>"
                    ),
                )
            changed.writestr(name, payload)
    with pytest.raises(ReportError, match="export_verification_failed"):
        verify(stream.getvalue(), Format.POWERPOINT, doc)


def test_output_refuses_existing_file_and_traversal(tmp_path: Path) -> None:
    output = OutputDirectory(tmp_path)
    output.publish("report.json", b"first")
    with pytest.raises(ReportError, match="report_output_exists"):
        output.publish("report.json", b"second")
    with pytest.raises(ReportError, match="invalid_report_output"):
        output.publish("../escaped.json", b"bad")
    assert [item.name for item in tmp_path.iterdir()] == ["report.json"]
    assert (tmp_path / "report.json").read_bytes() == b"first"


def test_directory_swapped_after_registration(tmp_path: Path) -> None:
    path = tmp_path / "output"
    path.mkdir()
    output = OutputDirectory(path)
    path.rename(tmp_path / "renamed")
    with pytest.raises(ReportError, match="report_output_failed"):
        output.publish("report.json", b"no")
    assert not list((tmp_path / "renamed").iterdir())


def test_output_refuses_redirected_directory(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    linked = tmp_path / "linked"
    if sys.platform == "win32":
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                (
                    "New-Item -ItemType Junction -Path "
                    f"'{str(linked).replace(chr(39), chr(39) * 2)}' -Target "
                    f"'{str(target).replace(chr(39), chr(39) * 2)}' | Out-Null"
                ),
            ],
            check=True,
            timeout=10,
        )
    else:
        linked.symlink_to(target, target_is_directory=True)
    with pytest.raises(ReportError, match="invalid_report_output"):
        OutputDirectory(linked)
    assert not list(target.iterdir())


def test_verification_failure_is_not_published(tmp_path: Path, approved: Approved) -> None:
    class BadFileCatalog(ReportCatalog):
        def _prepare(self, report: Approved, language: Language, fmt: Format) -> bytes:
            doc = document(report, language)
            verify(b"{}", fmt, doc)
            return b"{}"

    catalog = BadFileCatalog(tmp_path, Theme())
    status = catalog.register(approved)
    with pytest.raises(ReportError, match="export_verification_failed"):
        asyncio.run(catalog.export(status.report_id, Language.EN, Format.JSON))
    assert catalog.status(status.report_id).exports == ()
    assert not list(tmp_path.iterdir())


def test_cancelled_render_keeps_its_slot_until_the_worker_finishes(
    tmp_path: Path, approved: Approved
) -> None:
    entered, release = Event(), Event()

    class PausedCatalog(ReportCatalog):
        def _prepare(self, report: Approved, language: Language, fmt: Format) -> bytes:
            entered.set()
            assert release.wait(5)
            return super()._prepare(report, language, fmt)

    async def scenario() -> None:
        catalog = PausedCatalog(tmp_path, Theme())
        catalog.register(approved)
        export = asyncio.create_task(catalog.export(approved.id, Language.EN, Format.JSON))
        try:
            assert await asyncio.to_thread(entered.wait, 3)
            export.cancel()
            with pytest.raises(asyncio.CancelledError):
                await export
            with pytest.raises(ReportError, match="report_export_busy"):
                await catalog.export(approved.id, Language.AR, Format.JSON)
            assert not list(tmp_path.iterdir())
        finally:
            release.set()

    asyncio.run(scenario())
    assert not list(tmp_path.iterdir())


def test_approval_gate_checks_workflow_and_sources(fixture_config: Path) -> None:  # noqa: F811
    async def scenario() -> None:
        settings, sources, hub = await runtime_config(fixture_config)
        result = await LocalTools(sources, settings, hub=hub).generate_business_report(
            SourceArguments(source_id="weekly-hub")
        )
        for allowed, expected in (
            (False, "report_not_approved"),
            (True, "invalid_report_sources"),
        ):
            with pytest.raises(ReportError, match=expected):
                approved_snapshot(
                    result.execution_id,
                    result.report,
                    ["=1+1"],
                    result.lineage,
                    result.agents,
                    verified=allowed,
                )
        with pytest.raises(ReportError, match="report_totals_mismatch"):
            approved_snapshot(
                result.execution_id,
                result.report.model_copy(update={"profit_halalas": 1}),
                result.sources,
                result.lineage,
                result.agents,
                verified=True,
            )

    asyncio.run(scenario())


def test_cli_single_approval_multi_format(fixture_config: Path, tmp_path: Path) -> None:  # noqa: F811
    output = tmp_path / "reports"
    output.mkdir()
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "platform_core.cli",
            "report",
            "--config",
            str(fixture_config),
            "--source",
            "weekly-hub",
            "--output-dir",
            str(output),
            "--format",
            "json",
            "--format",
            "md",
            "--language",
            "ar",
        ],
        capture_output=True,
        timeout=25,
        check=True,
    )
    status = json.loads(process.stdout)
    assert status["state"] == "approved"
    assert len(status["exports"]) == 2
    for receipt in status["exports"]:
        payload = (output / receipt["filename"]).read_bytes()
        assert status["report_id"].replace("-", "") in receipt["filename"]
        assert receipt["sha256"] == sha256(payload).hexdigest()
    data = json.loads(next(output.glob("*.json")).read_bytes())
    assert data["direction"] == "rtl"
    assert ("profit_halalas", 430_000) in [(m["key"], m["value"]) for m in data["metrics"]]


def test_report_tools_over_real_stdio(fixture_config: Path, tmp_path: Path) -> None:  # noqa: F811
    async def scenario() -> None:
        out = tmp_path / "reports"
        out.mkdir()
        args = [
            "-m",
            "platform_core.mcp_server",
            "--config",
            str(fixture_config),
            "--report-output",
            str(out),
        ]
        env = {key: value for key, value in os.environ.items() if key == "SYSTEMROOT"}
        async with Client(
            StdioServerParameters(command=sys.executable, args=args, env=env),
            read_timeout_seconds=30,
        ) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert len(tools) == 16
            assert tools["export_approved_report"].annotations
            assert not tools["export_approved_report"].annotations.read_only_hint
            result = await client.call_tool("request_approved_report", {"source_id": "weekly-hub"})
            assert result.structured_content and not result.is_error
            report_id = result.structured_content["report_id"]
            latest = {"report_id": report_id}
            assert (await client.call_tool("get_report_status", latest)).structured_content == (
                result.structured_content
            )
            for fmt in Format:
                receipt = await client.call_tool(
                    "export_approved_report", {**latest, "format": fmt.value, "language": "ar"}
                )
                assert receipt.structured_content and not receipt.is_error, receipt
                assert (out / receipt.structured_content["filename"]).is_file()
            for bad in (
                {**latest, "format": "pdf", "path": "../outside.pdf"},
                {**latest, "format": "pdf", "language": "ar"},
                {"report_id": str(uuid4()), "format": "pdf"},
            ):
                assert (await client.call_tool("export_approved_report", bad)).is_error
            review = await client.call_tool("get_report_review", latest)
            assert review.structured_content
            assert review.structured_content["verified"]
            assert len(review.structured_content["exports"]) == 5
            assert len(list(out.iterdir())) == 5

    asyncio.run(scenario())
