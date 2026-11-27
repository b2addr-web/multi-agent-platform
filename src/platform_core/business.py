"""Weekly reporting workflow and deterministic synthetic business workers."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, field_validator

from .contracts import WEEKLY_OBJECTIVE as WEEKLY_OBJECTIVE
from .contracts import AgentName, SourceId, TaskRequest, TaskResult, TaskStatus
from .providers import ModelBudget, ModelProvider, ModelReply
from .workflow import Finding, Plan, Registry, ScopeError, Step

MAX_INPUT_BYTES = 64 * 1024
ISO_WEEK_PATTERN = r"^[0-9]{4}-W[0-9]{2}$"


class WeeklyRow(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: SourceId
    week: Annotated[str, Field(pattern=ISO_WEEK_PATTERN)]
    currency: Literal["SAR"] = "SAR"
    orders: Annotated[StrictInt, Field(ge=0)]
    revenue_halalas: StrictInt
    operating_cost_halalas: StrictInt
    campaign_spend_halalas: StrictInt
    conversions: Annotated[StrictInt, Field(ge=0)]
    # Physical source IDs for each metric. Legacy snapshots use their own source ID.
    lineage: dict[str, tuple[str, ...]] | None = None

    @field_validator("week")
    @classmethod
    def check_iso_week(cls, week: str) -> str:
        date.fromisocalendar(int(week[:4]), int(week[6:]), 1)
        return week

    @property
    def citations(self) -> list[str]:
        return (
            sorted({source for sources in self.lineage.values() for source in sources})
            if self.lineage
            else [self.source_id]
        )


class WeeklyReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["weekly_report"]
    week: str
    currency: Literal["SAR"]
    orders: StrictInt
    revenue_halalas: StrictInt
    operating_cost_halalas: StrictInt
    campaign_spend_halalas: StrictInt
    profit_halalas: StrictInt
    conversions: StrictInt


class SyntheticSource:
    def __init__(self, rows: Mapping[str, WeeklyRow]) -> None:
        self._rows = dict(rows)

    def read(self, tenant_id: str) -> WeeklyRow:
        if tenant_id not in self._rows:
            raise ScopeError("Dataset unavailable")
        return self._rows[tenant_id]


@dataclass(frozen=True)
class Manager:
    provider: ModelProvider
    require_approval: bool = False

    async def plan(self, objective: str, budget: ModelBudget) -> tuple[Plan, ModelReply]:
        reply = await self.provider.classify(objective, budget)
        if reply.text.strip() != "weekly_report":
            # Return no executable steps. The engine records usage before rejecting the plan.
            return Plan((), ""), reply
        return Plan(
            (
                Step("data", AgentName.DATA),
                Step("sales", AgentName.SALES, ("data",)),
                Step("finance", AgentName.FINANCE, ("data",)),
                Step("marketing", AgentName.MARKETING, ("data",)),
                Step(
                    "report",
                    AgentName.REPORTING,
                    ("sales", "finance", "marketing"),
                    approval=self.require_approval,
                ),
                Step("review", AgentName.REVIEWER, ("data", "report"), corrects="report"),
            ),
            "report",
        ), reply


def _result(
    request: TaskRequest,
    agent: AgentName,
    output: dict[str, object],
    sources: list[str],
    status: TaskStatus = TaskStatus.SUCCEEDED,
) -> TaskResult:
    return TaskResult(
        task_id=request.task_id,
        tenant_id=request.tenant_id,
        agent=agent,
        status=status,
        output=output,
        sources=sources,
    )


@dataclass(frozen=True)
class DataWorker:
    source: SyntheticSource

    async def run(
        self,
        request: TaskRequest,
        inputs: Mapping[str, TaskResult],
        revision: int,
    ) -> TaskResult:
        row = self.source.read(request.tenant_id)
        return _result(request, AgentName.DATA, row.model_dump(), row.citations)


@dataclass(frozen=True)
class AnalysisWorker:
    agent: AgentName

    async def run(
        self,
        request: TaskRequest,
        inputs: Mapping[str, TaskResult],
        revision: int,
    ) -> TaskResult:
        row = WeeklyRow.model_validate(inputs["data"].output)
        output: dict[str, object]
        match self.agent:
            case AgentName.SALES:
                output = {"orders": row.orders, "revenue_halalas": row.revenue_halalas}
            case AgentName.FINANCE:
                profit = row.revenue_halalas - row.operating_cost_halalas
                output = {
                    "operating_cost_halalas": row.operating_cost_halalas,
                    "profit_halalas": profit - row.campaign_spend_halalas,
                }
            case AgentName.MARKETING:
                output = {
                    "campaign_spend_halalas": row.campaign_spend_halalas,
                    "conversions": row.conversions,
                }
            case _:
                raise ValueError("Invalid analysis agent")
        output.update(week=row.week, currency=row.currency)
        metric_sources = (
            sorted({source for key in output for source in row.lineage.get(key, ())})
            if row.lineage
            else row.citations
        )
        return _result(request, self.agent, output, metric_sources)


@dataclass(frozen=True)
class ReportingWorker:
    inject_error: bool = False
    persistent_error: bool = False

    async def run(
        self,
        request: TaskRequest,
        inputs: Mapping[str, TaskResult],
        revision: int,
    ) -> TaskResult:
        output: dict[str, object] = {"kind": "weekly_report"}
        sources: set[str] = set()
        for item in inputs.values():
            for name, value in item.output.items():
                if name in output and output[name] != value:
                    raise ValueError("Conflicting analysis fields")
                output[name] = value
            sources.update(item.sources)
        report = WeeklyReport.model_validate(output)
        payload = report.model_dump()
        if self.persistent_error or (self.inject_error and revision == 0):
            payload["profit_halalas"] += 100_000
        return _result(request, AgentName.REPORTING, payload, sorted(sources))


@dataclass(frozen=True)
class Reviewer:
    source: SyntheticSource

    async def run(
        self,
        request: TaskRequest,
        inputs: Mapping[str, TaskResult],
        revision: int,
    ) -> TaskResult:
        trusted = self.source.read(request.tenant_id)
        snapshot = WeeklyRow.model_validate(inputs["data"].output)
        draft = inputs["report"]
        findings = self.findings(
            trusted, snapshot, draft.output, draft.sources, inputs["data"].sources
        )
        return _result(
            request,
            AgentName.REVIEWER,
            {"findings": findings},
            [],
            TaskStatus.NEEDS_REVIEW if findings else TaskStatus.SUCCEEDED,
        )

    @staticmethod
    def findings(
        trusted: WeeklyRow,
        snapshot: WeeklyRow,
        report_data: dict[str, object],
        report_sources: list[str],
        snapshot_sources: list[str],
    ) -> list[Finding]:
        findings = []
        if (
            snapshot != trusted
            or report_sources != trusted.citations
            or snapshot_sources != trusted.citations
        ):
            findings.append(Finding.SOURCE)
        try:
            report = WeeklyReport.model_validate(report_data)
        except ValidationError:
            findings.append(Finding.SCHEMA)
        else:
            if (report.week, report.currency) != (trusted.week, trusted.currency):
                findings.append(Finding.PERIOD)
            names = (
                "orders",
                "revenue_halalas",
                "operating_cost_halalas",
                "campaign_spend_halalas",
                "conversions",
            )
            if any(getattr(report, name) != getattr(trusted, name) for name in names):
                findings.append(Finding.METRIC)
            if (
                report.profit_halalas
                + trusted.operating_cost_halalas
                + trusted.campaign_spend_halalas
                != trusted.revenue_halalas
            ):
                findings.append(Finding.PROFIT)
        return findings


def business_registry(
    provider: ModelProvider,
    *,
    require_approval: bool = False,
    reporting: ReportingWorker = ReportingWorker(),
    source: SyntheticSource | None = None,
) -> Registry:
    source = source or SyntheticSource(
        {
            "synthetic-a": WeeklyRow(
                source_id="weekly-a",
                week="2026-W47",
                orders=42,
                revenue_halalas=1_250_000,
                operating_cost_halalas=700_000,
                campaign_spend_halalas=120_000,
                conversions=16,
            ),
            "synthetic-b": WeeklyRow(
                source_id="weekly-b",
                week="2026-W47",
                orders=19,
                revenue_halalas=650_000,
                operating_cost_halalas=420_000,
                campaign_spend_halalas=50_000,
                conversions=7,
            ),
        }
    )
    return Registry(
        Manager(provider, require_approval),
        {
            AgentName.DATA: DataWorker(source),
            AgentName.SALES: AnalysisWorker(AgentName.SALES),
            AgentName.FINANCE: AnalysisWorker(AgentName.FINANCE),
            AgentName.MARKETING: AnalysisWorker(AgentName.MARKETING),
            AgentName.REPORTING: reporting,
            AgentName.REVIEWER: Reviewer(source),
        },
    )
