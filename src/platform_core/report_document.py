"""Localized publication model containing only independently reviewed evidence."""

import re
import tomllib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .business import WeeklyReport
from .contracts import AgentName
from .mcp_sources import SOURCE_PATTERN


class Language(StrEnum):
    EN = "en"
    AR = "ar"


class Format(StrEnum):
    PDF = "pdf"
    EXCEL = "xlsx"
    POWERPOINT = "pptx"
    MARKDOWN = "md"
    JSON = "json"


class ReportError(Exception):
    """A fixed report publication error code."""


Hex = Annotated[str, Field(pattern=r"^[0-9A-Fa-f]{6}$")]


class Theme(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ink: Hex = "142F3D"
    accent: Hex = "137D71"
    pale: Hex = "EAF4F1"


def load_theme(path: Path | None) -> Theme:
    if path is None:
        return Theme()
    with path.open("rb") as stream:
        payload = stream.read(4097)
    if len(payload) > 4096:
        raise ReportError("invalid_template")
    try:
        return Theme.model_validate(tomllib.loads(payload.decode("utf-8")))
    except ValueError:
        raise ReportError("invalid_template") from None


KEYS = (
    "orders",
    "revenue_halalas",
    "operating_cost_halalas",
    "campaign_spend_halalas",
    "profit_halalas",
    "conversions",
)
MONEY = KEYS[1:5]
_CHECKS = ("reconciled_totals", "scoped_sources", "allowlisted_content")


@dataclass(frozen=True)
class Approved:
    id: UUID
    week: str
    metrics: tuple[int, ...]
    sources: tuple[str, ...]
    evidence: tuple[tuple[str, str, int], ...]
    corrections: int = 0
    checks: tuple[str, ...] = _CHECKS


def approved_snapshot(
    execution_id: UUID,
    report: WeeklyReport,
    sources: list[str],
    lineage: dict[str, dict[str, tuple[int, ...]]] | None,
    agents: list[AgentName],
    *,
    verified: bool,
    corrections: int = 0,
) -> Approved:
    if not verified or set(agents) != set(AgentName):
        raise ReportError("report_not_approved")
    if not re.fullmatch(r"\d{4}-W\d{2}", report.week):
        raise ReportError("invalid_report_period")
    try:
        date.fromisocalendar(int(report.week[:4]), int(report.week[-2:]), 1)
    except ValueError:
        raise ReportError("invalid_report_period") from None
    if (
        not 1 <= len(sources) <= 12
        or len(set(sources)) != len(sources)
        or any(not re.fullmatch(SOURCE_PATTERN, value) for value in sources)
    ):
        raise ReportError("invalid_report_sources")
    if report.profit_halalas != (
        report.revenue_halalas - report.operating_cost_halalas - report.campaign_spend_halalas
    ):
        raise ReportError("report_totals_mismatch")
    data = report.model_dump()
    metrics = tuple(data[key] for key in KEYS)
    if any(type(value) is not int or abs(value) >= 10**15 for value in metrics):
        raise ReportError("report_metric_out_of_range")
    if report.orders < 0 or report.conversions < 0:
        raise ReportError("report_metric_out_of_range")
    evidence: list[tuple[str, str, int]] = []
    if lineage is not None:
        if set(lineage) != set(KEYS):
            raise ReportError("report_lineage_mismatch")
        for key in KEYS:
            refs = lineage[key]
            if (
                not refs
                or not set(refs) <= set(sources)
                or any(
                    not 1 <= len(rows) <= 1000
                    or len(set(rows)) != len(rows)
                    or any(type(row) is not int or not 1 <= row <= 1000 for row in rows)
                    for rows in refs.values()
                )
            ):
                raise ReportError("report_lineage_mismatch")
            evidence.extend((key, src, len(rows)) for src, rows in sorted(refs.items()))
        if {source for _, source, _ in evidence} != set(sources):
            raise ReportError("report_lineage_mismatch")
    return Approved(
        execution_id, report.week, metrics, tuple(sources), tuple(evidence), corrections
    )


def money(halalas: int) -> Decimal:
    return Decimal(halalas) / 100


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    value: int
    unit: str

    @property
    def display(self) -> str:
        return f"{money(self.value):,.2f}" if self.key in MONEY else f"{self.value:,}"


@dataclass(frozen=True)
class Document:
    approved: Approved
    language: Language
    title: str
    period: str
    summary_title: str
    chart_title: str
    metrics_title: str
    evidence_title: str
    review_title: str
    metrics: tuple[Metric, ...]
    summary: str
    notes: tuple[tuple[str, str], ...]
    review: str
    columns: tuple[str, str, str]
    evidence_columns: tuple[str, str, str]

    @property
    def chart(self) -> tuple[Metric, ...]:
        return tuple(metric for metric in self.metrics if metric.key in MONEY)

    @property
    def rtl(self) -> bool:
        return self.language is Language.AR


def document(report: Approved, language: Language) -> Document:
    ar = language is Language.AR
    labels = (
        ("الطلبات", "الإيرادات", "تكاليف التشغيل", "إنفاق الحملات", "صافي الربح", "التحويلات")
        if ar
        else ("Orders", "Revenue", "Operating costs", "Campaign spend", "Net profit", "Conversions")
    )
    metrics = tuple(
        Metric(
            key,
            label,
            value,
            ("ريال" if ar else "SAR") if key in MONEY else ("عدد" if ar else "Count"),
        )
        for key, label, value in zip(KEYS, labels, report.metrics, strict=True)
    )
    orders, revenue, cost, spend, profit, conversions = [item.display for item in metrics]
    if ar:
        issues = (
            f"أعاد المراجع التقرير للتصحيح. عدد جولات التصحيح: {report.corrections}."
            if report.corrections
            else "لم تبق مشكلات مانعة للاعتماد."
        )
        notes = (
            ("المبيعات", f"سجّل المصدر {orders} طلبا بإيرادات بلغت {revenue} ريال."),
            ("المالية", f"بلغت تكاليف التشغيل {cost} ريال، وصافي الربح {profit} ريال."),
            ("التسويق", f"بلغ إنفاق الحملات {spend} ريال وسجّل المصدر {conversions} تحويلا."),
            (
                "المشكلات وحدود البيانات",
                f"{issues} تغطي البيانات أسبوعا واحدا.",
            ),
            ("التوصيات", "طابق مؤشرات الإنفاق والتحويلات مع سجل الإسناد قبل تقييم فعالية الحملات."),
        )
        return Document(
            report,
            language,
            "تقرير الأعمال الأسبوعي",
            "الفترة",
            "الملخص التنفيذي",
            "المؤشرات المالية بالريال",
            "مؤشرات الأداء",
            "مصادر البيانات",
            "نتيجة المراجعة",
            metrics,
            f"بلغت الإيرادات {revenue} ريال وصافي الربح {profit} ريال خلال الأسبوع.",
            notes,
            "معتمد بعد مطابقة الحسابات ومصادر البيانات.",
            ("المؤشر", "القيمة", "الوحدة"),
            ("المؤشر", "المصدر", "عدد السجلات"),
        )
    issues = (
        f"The reviewer requested correction. Revision rounds: {report.corrections}."
        if report.corrections
        else "No blocking issues remained."
    )
    notes = (
        ("Sales", f"The source recorded {orders} orders and {revenue} SAR in revenue."),
        ("Finance", f"Operating costs were {cost} SAR and net profit was {profit} SAR."),
        ("Marketing", f"Campaign spend was {spend} SAR with {conversions} recorded conversions."),
        ("Issues and coverage", f"{issues} Evidence covers one reporting week."),
        (
            "Recommendations",
            "Reconcile campaign spend and conversions to attribution records "
            "before evaluating campaign effectiveness.",
        ),
    )
    return Document(
        report,
        language,
        "Weekly Business Report",
        "Period",
        "Executive summary",
        "Financial indicators in SAR",
        "Key performance indicators",
        "Data sources",
        "Review result",
        metrics,
        f"Revenue was {revenue} SAR and net profit was {profit} SAR for the week.",
        notes,
        "Approved after reconciliation of calculations and data sources.",
        ("Metric", "Value", "Unit"),
        ("Metric", "Source", "Record count"),
    )
