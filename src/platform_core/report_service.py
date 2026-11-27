"""Hold approved reports locally and publish only verified exports."""

import asyncio
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from .report_document import Approved, Format, Language, ReportError, Theme, document
from .report_render import render
from .report_storage import OutputDirectory
from .report_verify import verify

MAX_APPROVALS = 24


class Receipt(BaseModel):
    model_config = ConfigDict(frozen=True)

    filename: str
    format: Format
    language: Language
    bytes: int
    sha256: str
    verified: Literal[True] = True


class ReportStatus(BaseModel):
    report_id: UUID
    state: Literal["approved"] = "approved"
    week: str
    exports: tuple[Receipt, ...]


class ReportReview(BaseModel):
    report_id: UUID
    verified: Literal[True] = True
    checks: tuple[str, ...]
    sources: tuple[str, ...]
    corrections: int
    exports: tuple[Receipt, ...]


class ReportCatalog:
    def __init__(self, directory: Path, theme: Theme) -> None:
        self.output = OutputDirectory(directory)
        self.theme = theme
        self._approvals: dict[UUID, Approved] = {}
        self._exports: dict[UUID, dict[tuple[Language, Format], Receipt]] = {}
        self._rendering: asyncio.Task[bytes] | None = None

    def register(self, report: Approved) -> ReportStatus:
        if len(self._approvals) >= MAX_APPROVALS:
            raise ReportError("report_session_limit")
        self._approvals[report.id] = report
        self._exports[report.id] = {}
        return self.status(report.id)

    def _report(self, report_id: UUID) -> Approved:
        if report_id not in self._approvals:
            raise ReportError("report_not_available")
        return self._approvals[report_id]

    def status(self, report_id: UUID) -> ReportStatus:
        report = self._report(report_id)
        return ReportStatus(
            report_id=report.id, week=report.week, exports=tuple(self._exports[report_id].values())
        )

    def review(self, report_id: UUID) -> ReportReview:
        report = self._report(report_id)
        return ReportReview(
            report_id=report.id,
            checks=report.checks,
            sources=report.sources,
            corrections=report.corrections,
            exports=tuple(self._exports[report_id].values()),
        )

    def _prepare(self, report: Approved, language: Language, fmt: Format) -> bytes:
        doc = document(report, language)
        try:
            payload = render(doc, fmt, self.theme)
        except ImportError:
            raise ReportError("install_reports_extra") from None
        except Exception:
            raise ReportError("report_render_failed") from None
        verify(payload, fmt, doc)
        return payload

    async def export(self, report_id: UUID, language: Language, fmt: Format) -> Receipt:
        report = self._report(report_id)
        key = language, fmt
        if key in self._exports[report_id]:
            raise ReportError("report_already_exported")
        if self._rendering is not None:
            raise ReportError("report_export_busy")

        def clear(task: asyncio.Task[bytes]) -> None:
            self._rendering = None
            if not task.cancelled():
                task.exception()

        task = asyncio.create_task(asyncio.to_thread(self._prepare, report, language, fmt))
        self._rendering = task
        try:
            payload = await asyncio.shield(task)
            name = f"weekly-{report.week}-{report.id.hex}-{language.value}.{fmt.value}"
            self.output.publish(name, payload)
            receipt = Receipt(
                filename=name,
                format=fmt,
                language=language,
                bytes=len(payload),
                sha256=sha256(payload).hexdigest(),
            )
            self._exports[report_id][key] = receipt
            return receipt
        finally:
            if task.done():
                clear(task)
            else:
                # A timed-out client cannot publish or queue more threads while this finishes.
                task.add_done_callback(clear)
