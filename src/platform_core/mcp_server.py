"""Local MCP transport for analysis and opt-in publication of reviewed reports."""

import argparse
import asyncio
import logging
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from io import TextIOWrapper
from pathlib import Path
from typing import Annotated, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from . import __version__
from .agents import AGENT_DEFINITIONS
from .ai_config import AISettings, Mode, runtime_config
from .bi_agent import (
    BI_AGENT_ID,
    BIArguments,
    BIHorizon,
    BIMeasures,
    BIOutput,
    BIProject,
    BIReceiptRef,
    PowerBIAgent,
)
from .bi_data import BIError, load_dataset
from .business import (
    WEEKLY_OBJECTIVE,
    Reviewer,
    SyntheticSource,
    WeeklyReport,
    WeeklyRow,
    business_registry,
)
from .contracts import AgentName, SourceId, TaskRequest
from .data_connectors import default_registry
from .data_schema import HubSnapshot, Quality
from .demo import demo_results
from .intelligence import Advice, Usage, run_intelligent_report, run_scoped_advice
from .json_input import load_json
from .mcp_sources import load_sources
from .model_transport import ModelFailure
from .providers import FakeProvider, ModelBudget, ModelReply
from .reasoning import Finding as EvidenceClaim
from .reasoning import canonical_claim, facts, finance_code, preferred_claim, verify_claims
from .report_document import Format, Language, ReportError, approved_snapshot, load_theme
from .report_service import Receipt, ReportCatalog, ReportReview, ReportStatus
from .workflow import (
    Finding,
    Limits,
    Plan,
    Principal,
    Registry,
    Snapshot,
    State,
    Step,
    WorkflowEngine,
)

TOOL_TIMEOUT_SECONDS = 5.0
MAX_STDIN_CHARS = 65536
MAX_CONCURRENT_CALLS = 4
Analysis = Literal[AgentName.SALES, AgentName.FINANCE, AgentName.MARKETING]
CatalogAgent = AgentName | Literal["power_bi"]
_LOG = logging.getLogger(__name__)


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentArguments(Arguments):
    agent_id: CatalogAgent


class SourceArguments(Arguments):
    source_id: SourceId


class ReviewArguments(SourceArguments):
    report: WeeklyReport
    sources: Annotated[list[SourceId], Field(max_length=16)]
    claims: Annotated[list[EvidenceClaim], Field(max_length=4)] = Field(default_factory=list)


class ReportArguments(Arguments):
    report_id: UUID


class ExportArguments(ReportArguments):
    format: Format
    language: Language = Language.EN


class AgentInfo(BaseModel):
    agent_id: CatalogAgent
    responsibility: str
    capabilities: tuple[str, ...]


class AgentsOutput(BaseModel):
    agents: list[AgentInfo]


class SourceInfo(BaseModel):
    source_id: SourceId
    week: str
    currency: Literal["SAR"]


class SourcesOutput(BaseModel):
    sources: list[SourceInfo]


class AnalysisOutput(BaseModel):
    execution_id: UUID
    agent_id: Analysis
    sources: list[SourceId]
    week: str
    currency: Literal["SAR"]
    metrics: dict[str, int]
    explanation: EvidenceClaim | None = None
    model_choice: str | None = None
    model_usage: list[Usage] | None = None


class ReportOutput(BaseModel):
    execution_id: UUID
    agents: list[AgentName]
    sources: list[SourceId]
    report: WeeklyReport
    mode: Mode = Mode.DETERMINISTIC
    advice: Advice | None = None
    lineage: dict[str, dict[str, tuple[int, ...]]] | None = None
    operating_result: EvidenceClaim


class ReviewOutput(BaseModel):
    verified: bool
    findings: list[Finding]


class DemoOutput(BaseModel):
    scenarios: list[dict[str, JsonValue]]


class ConnectorsOutput(BaseModel):
    connectors: list[str]


class QualityOutput(BaseModel):
    merge_id: str
    ready: bool
    missing_domains: list[str]
    sources: list[Quality]


_CAPABILITIES = {
    AgentName.MANAGER: ("plan_allowlisted_workflow", "dispatch_scoped_tasks"),
    AgentName.DATA: ("read_configured_snapshot",),
    AgentName.SALES: ("calculate_sales_metrics",),
    AgentName.FINANCE: ("calculate_financial_metrics",),
    AgentName.MARKETING: ("calculate_marketing_metrics",),
    AgentName.REPORTING: ("assemble_draft_from_dependencies",),
    AgentName.REVIEWER: ("verify_snapshot_and_draft", "request_bounded_correction"),
}


class ToolFailure(Exception):
    """An error code safe to send to the client."""


@dataclass(frozen=True)
class AnalysisPlanner:
    agent: Analysis

    async def plan(self, objective: str, budget: ModelBudget) -> tuple[Plan, ModelReply]:
        return (
            Plan(
                (Step("data", AgentName.DATA), Step("analysis", self.agent, ("data",))), "analysis"
            ),
            ModelReply("", 0, 0, Decimal(0), True),
        )


class LocalTools:
    def __init__(
        self,
        sources: Mapping[str, WeeklyRow],
        settings: AISettings | None = None,
        *,
        hub: HubSnapshot | None = None,
        reports: ReportCatalog | None = None,
        power_bi: PowerBIAgent | None = None,
    ) -> None:
        self.sources = dict(sources)
        self.settings = settings or AISettings()
        self.hub = hub
        self.reports = reports
        self.power_bi = power_bi
        self.agents = {
            item.name: AgentInfo(
                agent_id=item.name,
                responsibility=item.responsibility,
                capabilities=_CAPABILITIES[item.name],
            )
            for item in AGENT_DEFINITIONS
        }

    def _source(self, source_id: str) -> WeeklyRow:
        row = self.sources.get(source_id)
        if row is None:
            if self.hub is not None and self.hub.id == source_id:
                raise ToolFailure("source_quality_failed")
            raise ToolFailure("source_not_available")
        return row

    async def list_agents(self, args: Arguments) -> AgentsOutput:
        agents = list(self.agents.values())
        if self.power_bi is not None:
            agents.append(self._power_bi_info())
        return AgentsOutput(agents=agents)

    async def get_agent_info(self, args: AgentArguments) -> AgentInfo:
        if args.agent_id == BI_AGENT_ID:
            if self.power_bi is None:
                raise ToolFailure("agent_not_enabled")
            return self._power_bi_info()
        return self.agents[AgentName(args.agent_id)]

    @staticmethod
    def _power_bi_info() -> AgentInfo:
        return AgentInfo(
            agent_id=BI_AGENT_ID,
            responsibility="build and review local Power BI semantic models and reports",
            capabilities=(
                "inspect_configured_star_schema",
                "validate_fixed_dax_catalog",
                "compute_statistics",
                "write_reviewed_project_to_configured_directory",
            ),
        )

    async def list_data_sources(self, args: Arguments) -> SourcesOutput:
        return SourcesOutput(
            sources=[
                SourceInfo(source_id=row.source_id, week=row.week, currency=row.currency)
                for row in self.sources.values()
            ]
        )

    async def _execute(self, source_id: str, analysis: Analysis | None = None) -> Snapshot:
        row = self._source(source_id)
        roles = (
            frozenset(self.agents)
            if analysis is None
            else frozenset((AgentName.MANAGER, AgentName.DATA, analysis))
        )
        principal = Principal("mcp-local", "stdio", roles)
        base = business_registry(FakeProvider(), source=SyntheticSource({principal.tenant_id: row}))
        registry = (
            base
            if analysis is None
            else Registry(
                AnalysisPlanner(analysis),
                {role: base.workers[role] for role in roles if role != AgentName.MANAGER},
            )
        )
        engine = WorkflowEngine(registry, Limits(seconds=4, task_seconds=1))
        request = TaskRequest(
            tenant_id=principal.tenant_id,
            requested_by=principal.actor_id,
            objective=WEEKLY_OBJECTIVE,
        )
        snapshot = await engine.advance(principal, engine.submit(principal, request, "tool"))
        if snapshot.state != State.SUCCEEDED or snapshot.report is None:
            if any(item.code in {"execution_timeout", "task_timeout"} for item in snapshot.events):
                raise ToolFailure("tool_timeout")
            raise ToolFailure("workflow_failed")
        return snapshot

    async def _analysis(self, args: SourceArguments, agent: Analysis) -> AnalysisOutput:
        result = await self._execute(args.source_id, agent)
        assert result.report is not None
        row = self._source(args.source_id)
        metrics = {key: value for key, value in result.report.output.items() if type(value) is int}
        if agent is AgentName.FINANCE:
            net = facts(row)["profit_halalas"]
            if metrics.get("profit_halalas") != net:
                raise ToolFailure("report_evidence_mismatch")
        explanation = preferred_claim(row, agent)
        choice = None
        usage = None
        if self.settings.mode != Mode.DETERMINISTIC:
            try:
                explanation, choice, usage = await run_scoped_advice(row, agent, self.settings)
            except ModelFailure as exc:
                raise ToolFailure(str(exc)) from None
        if not verify_claims(row, [explanation]):
            raise ToolFailure("advice_evidence_mismatch")
        return AnalysisOutput(
            execution_id=result.id,
            agent_id=agent,
            sources=result.report.sources,
            week=row.week,
            currency=row.currency,
            metrics=metrics,
            explanation=explanation,
            model_choice=choice,
            model_usage=usage,
        )

    async def analyze_sales(self, args: SourceArguments) -> AnalysisOutput:
        return await self._analysis(args, AgentName.SALES)

    async def analyze_finance(self, args: SourceArguments) -> AnalysisOutput:
        return await self._analysis(args, AgentName.FINANCE)

    async def analyze_marketing(self, args: SourceArguments) -> AnalysisOutput:
        return await self._analysis(args, AgentName.MARKETING)

    async def generate_business_report(self, args: SourceArguments) -> ReportOutput:
        report, _ = await self._generate(args)
        return report

    async def _generate(self, args: SourceArguments) -> tuple[ReportOutput, int]:
        advice = None
        if self.settings.mode == Mode.DETERMINISTIC:
            result = await self._execute(args.source_id)
        else:
            try:
                result, advice = await run_intelligent_report(
                    self._source(args.source_id),
                    self.settings,
                )
            except ModelFailure as exc:
                raise ToolFailure(str(exc)) from None
        assert result.report is not None
        weekly = WeeklyReport.model_validate(result.report.output)
        report = ReportOutput(
            execution_id=result.id,
            agents=list(dict.fromkeys(AgentName(event.agent_id) for event in result.events)),
            sources=result.report.sources,
            report=weekly,
            mode=self.settings.mode,
            advice=advice,
            operating_result=canonical_claim(
                self._source(args.source_id), finance_code(weekly.profit_halalas)
            ),
            lineage=(
                self.hub.records if self.hub is not None and self.hub.id == args.source_id else None
            ),
        )

        return report, sum(event.code == "revision_requested" for event in result.events)

    async def review_report(self, args: ReviewArguments) -> ReviewOutput:
        row = self._source(args.source_id)
        findings = Reviewer.findings(
            row, row, args.report.model_dump(), args.sources, row.citations
        )
        if not verify_claims(row, args.claims):
            findings.append(Finding.CLAIM)
        return ReviewOutput(verified=not findings, findings=findings)

    def _reports(self) -> ReportCatalog:
        if self.reports is None:
            raise ReportError("report_output_disabled")
        return self.reports

    async def request_approved_report(self, args: SourceArguments) -> ReportStatus:
        catalog = self._reports()
        result, corrections = await self._generate(args)
        review = await self.review_report(
            ReviewArguments(
                source_id=args.source_id,
                report=result.report,
                sources=result.sources,
                claims=result.advice.findings
                if result.advice and result.advice.verified
                else [result.operating_result],
            )
        )
        return catalog.register(
            approved_snapshot(
                result.execution_id,
                result.report,
                result.sources,
                result.lineage,
                result.agents,
                verified=review.verified,
                corrections=corrections,
            )
        )

    async def export_approved_report(self, args: ExportArguments) -> Receipt:
        return await self._reports().export(args.report_id, args.language, args.format)

    async def get_report_status(self, args: ReportArguments) -> ReportStatus:
        return self._reports().status(args.report_id)

    async def get_report_review(self, args: ReportArguments) -> ReportReview:
        return self._reports().review(args.report_id)

    async def run_demo(self, args: Arguments) -> DemoOutput:
        return DemoOutput(scenarios=await demo_results())

    async def list_connector_types(self, args: Arguments) -> ConnectorsOutput:
        return ConnectorsOutput(connectors=sorted(default_registry().connectors))

    async def get_source_schema(self, args: SourceArguments) -> Quality:
        if self.hub is None or args.source_id not in self.hub.reports:
            raise ToolFailure("source_not_available")
        return self.hub.reports[args.source_id]

    def quality(self) -> QualityOutput:
        if self.hub is None:
            raise ToolFailure("source_not_available")
        return QualityOutput(
            merge_id=self.hub.id,
            ready=self.hub.row is not None,
            missing_domains=[domain.value for domain in self.hub.missing_domains],
            sources=list(self.hub.reports.values()),
        )

    async def check_data_quality(self, args: Arguments) -> QualityOutput:
        return self.quality()


InputT = TypeVar("InputT", bound=BaseModel)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    invoke: Callable[[Mapping[str, object]], Awaitable[BaseModel]]


def _tool(
    handler: Callable[[InputT], Awaitable[BaseModel]],
    description: str,
    input_model: type[InputT],
    output_model: type[BaseModel],
) -> Tool:
    async def invoke(arguments: Mapping[str, object]) -> BaseModel:
        return await handler(input_model.model_validate(arguments))

    return Tool(handler.__name__, description, input_model, output_model, invoke)


async def serve(tools: LocalTools, *, timeout_seconds: float = TOOL_TIMEOUT_SECONDS) -> None:
    from anyio import AsyncFile, to_thread
    from mcp import types
    from mcp.server import Server, ServerRequestContext
    from mcp.server.stdio import stdio_server

    class BoundedInput(AsyncFile[str]):
        def __init__(self, stream: TextIOWrapper) -> None:
            super().__init__(stream)
            self.stream = stream

        async def __aiter__(self) -> AsyncIterator[str]:
            while frame := await to_thread.run_sync(self.stream.readline, MAX_STDIN_CHARS + 1):
                if len(frame) > MAX_STDIN_CHARS:
                    _LOG.warning("mcp_frame_limit")
                    return
                try:
                    load_json(frame)
                except ValueError:
                    _LOG.warning("mcp_invalid_json_frame")
                    continue
                yield frame

    definitions = (
        _tool(tools.list_agents, "List enabled local agents.", Arguments, AgentsOutput),
        _tool(
            tools.get_agent_info,
            "Show a registered agent's role and effective capabilities.",
            AgentArguments,
            AgentInfo,
        ),
        _tool(
            tools.list_data_sources,
            "List preconfigured snapshot IDs, weeks and currencies.",
            Arguments,
            SourcesOutput,
        ),
        _tool(
            tools.analyze_sales,
            "Compute orders and revenue for an authorized source.",
            SourceArguments,
            AnalysisOutput,
        ),
        _tool(
            tools.analyze_finance,
            "Compute cost and profit for an authorized source.",
            SourceArguments,
            AnalysisOutput,
        ),
        _tool(
            tools.analyze_marketing,
            "Compute campaign spend and conversions.",
            SourceArguments,
            AnalysisOutput,
        ),
        _tool(
            tools.generate_business_report,
            "Execute all seven agents and return a reviewed report.",
            SourceArguments,
            ReportOutput,
        ),
        _tool(
            tools.review_report,
            "Verify a supplied report and its citations against the snapshot.",
            ReviewArguments,
            ReviewOutput,
        ),
        _tool(
            tools.run_demo,
            "Run synthetic reporting, correction and scope scenarios.",
            Arguments,
            DemoOutput,
        ),
    )
    registered = {item.name: item for item in definitions}
    if tools.hub is not None:
        registered.update(
            {
                item.name: item
                for item in (
                    _tool(
                        tools.list_connector_types,
                        "List supported read-only connector types.",
                        Arguments,
                        ConnectorsOutput,
                    ),
                    _tool(
                        tools.get_source_schema,
                        "Show mapping and schema of a configured source.",
                        SourceArguments,
                        Quality,
                    ),
                    _tool(
                        tools.check_data_quality,
                        "Inspect configured sources without raw records.",
                        Arguments,
                        QualityOutput,
                    ),
                )
            }
        )
    if tools.reports is not None:
        report_tools = (
            _tool(
                tools.request_approved_report,
                "Run all agents and hold an approved report.",
                SourceArguments,
                ReportStatus,
            ),
            _tool(
                tools.export_approved_report,
                "Verify and publish a selected format locally.",
                ExportArguments,
                Receipt,
            ),
            _tool(
                tools.get_report_status,
                "Show approval and export receipts for this session.",
                ReportArguments,
                ReportStatus,
            ),
            _tool(
                tools.get_report_review,
                "Show deterministic checks and source references.",
                ReportArguments,
                ReportReview,
            ),
        )
        registered.update((item.name, item) for item in report_tools)
    bi_tools: set[str] = set()
    if tools.power_bi is not None:
        bi = tools.power_bi
        configured = (
            _tool(
                bi.inspect_data_model, "Inspect the configured star schema.", BIArguments, BIOutput
            ),
            _tool(
                bi.generate_powerbi_project,
                "Generate a reviewed local PBIP project.",
                BIProject,
                BIOutput,
            ),
            _tool(
                bi.generate_dax_measures,
                "Return data-supported DAX measures.",
                BIArguments,
                BIOutput,
            ),
            _tool(
                bi.validate_dax_measures,
                "Verify DAX against the closed generated catalog.",
                BIMeasures,
                BIOutput,
            ),
            _tool(
                bi.analyze_business_trends,
                "Compute trends and segmented business statistics.",
                BIArguments,
                BIOutput,
            ),
            _tool(
                bi.forecast_business_performance,
                "Backtest and forecast monthly revenue.",
                BIHorizon,
                BIOutput,
            ),
            _tool(
                bi.review_powerbi_project,
                "Recheck a project from this session.",
                BIReceiptRef,
                BIOutput,
            ),
        )
        registered.update((item.name, item) for item in configured)
        bi_tools.update(item.name for item in configured)
    catalog = [
        types.Tool(
            name=item.name,
            description=item.description,
            input_schema=item.input_model.model_json_schema(),
            output_schema=item.output_model.model_json_schema(mode="serialization"),
            annotations=types.ToolAnnotations(
                read_only_hint=item.name != "export_approved_report",
                destructive_hint=False,
                open_world_hint=False,
            ),
        )
        for item in registered.values()
    ]
    active = 0

    async def list_tools(
        ctx: ServerRequestContext[None],
        params: types.PaginatedRequestParams | None,
    ) -> types.ListToolsResult:
        return types.ListToolsResult(tools=catalog)

    def failure(code: str) -> types.CallToolResult:
        return types.CallToolResult(
            is_error=True, content=[types.TextContent(type="text", text=code)]
        )

    async def call_tool(
        ctx: ServerRequestContext[None],
        params: types.CallToolRequestParams,
    ) -> types.CallToolResult:
        nonlocal active
        item = registered.get(params.name)
        if item is None:
            return failure("unknown_tool")
        if active >= MAX_CONCURRENT_CALLS:
            return failure("server_busy")
        active += 1
        try:
            async with asyncio.timeout(25 if item.name in bi_tools else timeout_seconds):
                result = await item.invoke(params.arguments or {})
        except ValidationError:
            return failure("invalid_arguments")
        except (ToolFailure, ReportError, BIError) as exc:
            return failure(str(exc))
        except TimeoutError:
            return failure("tool_timeout")
        except Exception:
            _LOG.error("tool_execution_failed: %s", item.name)
            return failure("tool_execution_failed")
        finally:
            active -= 1
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=result.model_dump_json())],
            structured_content=result.model_dump(mode="json"),
        )

    server = Server[None](
        "multi-agent-local",
        version=__version__,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )
    stdin = TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
    try:
        async with stdio_server(stdin=BoundedInput(stdin)) as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())
    finally:
        stdin.detach()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the local stdio MCP server.")
    parser.add_argument("--root", type=Path, help="Operator-controlled local snapshot directory.")
    parser.add_argument("--source", action="append", default=[], metavar="ID=RELATIVE_JSON")
    parser.add_argument(
        "--config", type=Path, help="Explicit operator-selected TOML configuration."
    )
    parser.add_argument("--report-output", type=Path, help="Enable report tools in this directory.")
    parser.add_argument("--report-theme", type=Path, help="Operator-selected report theme TOML.")
    parser.add_argument(
        "--powerbi-data", type=Path, help="Enable BI using an operator-owned CSV directory."
    )
    parser.add_argument(
        "--powerbi-output", type=Path, help="Existing private output directory for PBIP projects."
    )
    args = parser.parse_args(argv)
    if args.report_theme is not None and args.report_output is None:
        parser.error("--report-theme requires --report-output")
    if (args.powerbi_data is None) != (args.powerbi_output is None):
        parser.error("--powerbi-data and --powerbi-output must be configured together")
    try:
        import mcp  # noqa: F401
    except ImportError:
        print("Install the optional mcp extra: uv sync --locked --extra mcp", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)

    async def start() -> int:
        try:
            if args.config is not None and (args.root is not None or args.source):
                raise ValueError("Use one source configuration method")
            settings, sources, hub = (
                await runtime_config(args.config)
                if args.config is not None
                else (AISettings(), load_sources(args.root, args.source), None)
            )
        except (OSError, RuntimeError, ValueError):
            print(
                "Invalid MCP source configuration; check the root, IDs and JSON.", file=sys.stderr
            )
            return 2
        timeout = (
            TOOL_TIMEOUT_SECONDS
            if settings.mode == Mode.DETERMINISTIC
            else settings.run_timeout_seconds + 1
        )
        try:
            reports = (
                ReportCatalog(args.report_output, load_theme(args.report_theme))
                if args.report_output is not None
                else None
            )
        except (ReportError, OSError):
            print("Invalid MCP report output directory or theme.", file=sys.stderr)
            return 2
        try:
            bi = (
                PowerBIAgent(
                    await asyncio.to_thread(load_dataset, args.powerbi_data), args.powerbi_output
                )
                if args.powerbi_data is not None
                else None
            )
        except (OSError, ValueError):
            print("Invalid Power BI source or output configuration.", file=sys.stderr)
            return 2
        await serve(
            LocalTools(sources, settings, hub=hub, reports=reports, power_bi=bi),
            timeout_seconds=timeout,
        )
        return 0

    try:
        return asyncio.run(start())
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
