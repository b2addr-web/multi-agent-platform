import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from platform_core.agents import agent_names
from platform_core.business import WEEKLY_OBJECTIVE, Manager, ReportingWorker, business_registry
from platform_core.contracts import AgentName, TaskRequest, TaskResult, TaskStatus
from platform_core.providers import FakeProvider, ModelBudget, ModelReply, OpenAIAdapter
from platform_core.workflow import (
    Finding,
    Limits,
    Plan,
    Principal,
    Registry,
    ScopeError,
    State,
    Step,
    TransientError,
    Worker,
    WorkflowEngine,
)

ROLES = frozenset(str(agent) for agent in agent_names())
ALPHA = Principal("synthetic-a", "analyst", ROLES)
BETA = Principal("synthetic-b", "analyst", ROLES)


def submit(engine: WorkflowEngine, principal: Principal = ALPHA, key: str = "weekly") -> UUID:
    return engine.submit(
        principal,
        TaskRequest(
            tenant_id=principal.tenant_id,
            requested_by=principal.actor_id,
            objective=WEEKLY_OBJECTIVE,
        ),
        key,
    )


def test_two_companies_and_all_seven_roles() -> None:
    async def scenario() -> None:
        engine = WorkflowEngine(business_registry(FakeProvider()))
        a, b = submit(engine), submit(engine, BETA)
        alpha, beta = await asyncio.gather(engine.advance(ALPHA, a), engine.advance(BETA, b))
        assert alpha.state == beta.state == State.SUCCEEDED
        assert alpha.report and beta.report
        assert alpha.report.output == {
            "kind": "weekly_report",
            "week": "2026-W47",
            "currency": "SAR",
            "orders": 42,
            "revenue_halalas": 1_250_000,
            "operating_cost_halalas": 700_000,
            "campaign_spend_halalas": 120_000,
            "profit_halalas": 430_000,
            "conversions": 16,
        }
        assert beta.report.output["profit_halalas"] == 180_000
        assert alpha.report.sources == ["weekly-a"]
        assert beta.report.sources == ["weekly-b"]
        assert {event.agent_id for event in alpha.events} == ROLES
        assert all(
            event.tenant_id == ALPHA.tenant_id and event.execution_id == a for event in alpha.events
        )
        usage = [event.usage for event in alpha.events if event.usage]
        assert usage == [ModelReply("", 10, 1, Decimal(0), True)]
        alpha.report.output.clear()
        replay = await engine.advance(ALPHA, a)
        assert replay.report and replay.report.output["orders"] == 42
        assert replay.events == alpha.events
        assert submit(engine) == a != b

    asyncio.run(scenario())


@pytest.mark.parametrize("persistent", [False, True])
def test_reviewer_correction_and_exhaustion(persistent: bool) -> None:
    engine = WorkflowEngine(
        business_registry(
            FakeProvider(),
            reporting=ReportingWorker(inject_error=True, persistent_error=persistent),
        )
    )
    result = asyncio.run(engine.advance(ALPHA, submit(engine)))
    corrections = [event for event in result.events if event.code == "revision_requested"]
    findings = [finding for event in result.events for finding in event.findings]
    assert len(corrections) == 1
    assert findings == [Finding.PROFIT] * (2 if persistent else 1)
    assert (
        sum(
            event.agent_id == AgentName.DATA and event.state == State.RUNNING
            for event in result.events
        )
        == 1
    )
    if persistent:
        assert result.state == State.FAILED and result.report is None
        assert result.steps["review"] == State.FAILED
    else:
        assert result.state == State.SUCCEEDED and result.report
        assert result.report.output["profit_halalas"] == 430_000


def test_cross_tenant_operations_and_forged_request_are_denied() -> None:
    engine = WorkflowEngine(business_registry(FakeProvider(), require_approval=True))
    execution = submit(engine)
    with pytest.raises(ScopeError):
        engine.submit(
            BETA,
            TaskRequest(
                tenant_id=ALPHA.tenant_id, requested_by=BETA.actor_id, objective=WEEKLY_OBJECTIVE
            ),
            "forged",
        )
    with pytest.raises(ScopeError):
        engine.snapshot(BETA, execution)
    with pytest.raises(ScopeError):
        asyncio.run(engine.advance(BETA, execution))
    with pytest.raises(ScopeError):
        engine.cancel(BETA, execution)
    with pytest.raises(ScopeError):
        engine.decide(
            Principal(BETA.tenant_id, "approver", frozenset(), True), execution, "report", True
        )


@pytest.mark.parametrize("approved", [True, False])
def test_human_gate_preserves_checkpoint(approved: bool) -> None:
    async def scenario() -> None:
        engine = WorkflowEngine(business_registry(FakeProvider(), require_approval=True))
        execution = submit(engine)
        paused = await engine.advance(ALPHA, execution)
        assert paused.state == State.WAITING and paused.approvals == ("report",)
        assert paused.report is None and paused.steps["sales"] == State.SUCCEEDED
        with pytest.raises(ScopeError):
            engine.decide(ALPHA, execution, "report", approved)
        approver = Principal(ALPHA.tenant_id, "approver", frozenset(), True)
        engine.decide(approver, execution, "report", approved)
        result = await engine.advance(ALPHA, execution)
        assert result.state == (State.SUCCEEDED if approved else State.FAILED)
        assert bool(result.report) == approved
        assert (
            sum(
                event.agent_id == AgentName.DATA and event.state == State.RUNNING
                for event in result.events
            )
            == 1
        )

    asyncio.run(scenario())


@dataclass
class FixedPlanner:
    graph: Plan

    async def plan(self, objective: str, budget: ModelBudget) -> tuple[Plan, ModelReply]:
        return self.graph, ModelReply("weekly_report", 1, 1, Decimal(0), True)


def finished(request: TaskRequest, agent: str) -> TaskResult:
    return TaskResult(
        task_id=request.task_id,
        tenant_id=request.tenant_id,
        agent=agent,
        status=TaskStatus.SUCCEEDED,
    )


class Probe:
    def __init__(self, behavior: str) -> None:
        self.behavior = behavior
        self.calls = 0
        self.entered = asyncio.Event()

    async def run(
        self,
        request: TaskRequest,
        inputs: Mapping[str, TaskResult],
        revision: int,
    ) -> TaskResult:
        self.calls += 1
        self.entered.set()
        if self.behavior == "transient" and self.calls == 1:
            raise TransientError("secret payload")
        if self.behavior == "blocking":
            await asyncio.Future[None]()
        result = finished(request, "probe")
        if self.behavior == "forged":
            return result.model_copy(update={"tenant_id": "synthetic-b"})
        return result


def probe_engine(probe: Probe, limits: Limits = Limits()) -> tuple[WorkflowEngine, Principal]:
    planner = FixedPlanner(Plan((Step("probe", "probe"),), "probe"))
    engine = WorkflowEngine(Registry(planner, {"probe": probe}), limits)
    return engine, Principal(ALPHA.tenant_id, ALPHA.actor_id, ROLES | {"probe"})


@pytest.mark.parametrize(
    ("behavior", "expected", "calls", "code"),
    [
        ("transient", State.SUCCEEDED, 2, "transient_error"),
        ("blocking", State.FAILED, 2, "task_timeout"),
        ("forged", State.FAILED, 1, "invalid_scope_or_payload"),
    ],
)
def test_recovery_timeout_and_foreign_result(
    behavior: str,
    expected: State,
    calls: int,
    code: str,
) -> None:
    async def scenario() -> None:
        worker = Probe(behavior)
        engine, principal = probe_engine(worker, Limits(attempts=2, task_seconds=0.03))
        result = await engine.advance(principal, submit(engine, principal))
        assert result.state == expected and worker.calls == calls
        assert any(event.code == code for event in result.events)
        assert "secret payload" not in repr(result.events)
        assert bool(result.report) == (expected == State.SUCCEEDED)

    asyncio.run(scenario())


def test_running_cancellation_and_duplicate_advance() -> None:
    async def scenario() -> None:
        worker = Probe("blocking")
        engine, principal = probe_engine(worker)
        execution = submit(engine, principal)
        running = asyncio.create_task(engine.advance(principal, execution))
        await asyncio.wait_for(worker.entered.wait(), 1)
        assert (await engine.advance(principal, execution)).state == State.RUNNING
        engine.cancel(principal, execution)
        result = await asyncio.wait_for(running, 1)
        assert result.state == State.CANCELLED and result.steps["probe"] == State.CANCELLED
        assert worker.calls == 1 and result.report is None

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("steps", "limit", "code"),
    [
        ((Step("a", "probe", ("b",)), Step("b", "probe", ("a",))), 3, "invalid_plan_or_execution"),
        ((Step("a", "probe", ("missing",)),), 3, "invalid_plan_or_execution"),
        ((Step("a", "probe"), Step("b", "probe")), 1, "invalid_plan_or_execution"),
        ((Step("a", "probe"), Step("a", "probe")), 3, "invalid_plan_or_execution"),
        ((Step("a", "reporting"),), 3, "scope_denied"),
    ],
)
def test_plan_validation_precedes_worker_invocation(
    steps: tuple[Step, ...],
    limit: int,
    code: str,
) -> None:
    worker = Probe("normal")
    engine = WorkflowEngine(
        Registry(FixedPlanner(Plan(steps, "a")), {"probe": worker}), Limits(tasks=limit)
    )
    principal = Principal(ALPHA.tenant_id, ALPHA.actor_id, ROLES | {"probe"})
    result = asyncio.run(engine.advance(principal, submit(engine, principal)))
    assert result.state == State.FAILED and worker.calls == 0
    assert any(event.code == code for event in result.events)


def test_budget_stops_before_workers_and_idempotency_detects_conflict() -> None:
    engine = WorkflowEngine(
        business_registry(FakeProvider()), Limits(model_tokens=5, model_output_tokens=2)
    )
    execution = submit(engine)
    with pytest.raises(ValueError, match="conflicts"):
        engine.submit(
            ALPHA,
            TaskRequest(
                tenant_id=ALPHA.tenant_id, requested_by=ALPHA.actor_id, objective="different"
            ),
            "weekly",
        )
    result = asyncio.run(engine.advance(ALPHA, execution))
    assert result.state == State.FAILED and not result.steps
    assert any(event.code == "model_budget" for event in result.events)


def test_parallel_batch_and_sequential_dependency() -> None:
    async def scenario() -> None:
        both_started = asyncio.Event()
        started: set[str] = set()

        @dataclass
        class BarrierWorker:
            name: str

            async def run(
                self,
                request: TaskRequest,
                inputs: Mapping[str, TaskResult],
                revision: int,
            ) -> TaskResult:
                if self.name == "merge":
                    assert set(inputs) == {"first", "second"}
                else:
                    started.add(self.name)
                    if len(started) == 2:
                        both_started.set()
                    await asyncio.wait_for(both_started.wait(), 1)
                return finished(request, self.name)

        workers: dict[str, Worker] = {
            name: BarrierWorker(name) for name in ("first", "second", "merge")
        }
        graph = Plan(
            (
                Step("first", "first"),
                Step("second", "second"),
                Step("merge", "merge", ("first", "second")),
            ),
            "merge",
        )
        engine = WorkflowEngine(Registry(FixedPlanner(graph), workers), Limits(parallel=2))
        principal = Principal(ALPHA.tenant_id, ALPHA.actor_id, ROLES | workers.keys())
        result = await engine.advance(principal, submit(engine, principal))
        assert result.state == State.SUCCEEDED

    asyncio.run(scenario())


def test_openai_adapter_with_stubbed_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    sdk = pytest.importorskip("agents")
    mock = AsyncMock(
        return_value=SimpleNamespace(
            final_output="weekly_report",
            context_wrapper=SimpleNamespace(
                usage=SimpleNamespace(input_tokens=20, output_tokens=2)
            ),
        )
    )
    monkeypatch.setattr(sdk.Runner, "run", mock)
    adapter = OpenAIAdapter("offline-placeholder", "test-model", Decimal(1), Decimal(3))
    reply = asyncio.run(adapter.classify(WEEKLY_OBJECTIVE, ModelBudget(4096, 32, Decimal(1))))
    assert reply == ModelReply("weekly_report", 20, 2, Decimal("0.000026"), False)
    call = mock.await_args
    assert call and call.kwargs["max_turns"] == 1
    assert call.kwargs["run_config"].tracing_disabled
    assert not call.args[0].tools


def test_execution_deadline_stops_inflight_work() -> None:
    worker = Probe("blocking")
    engine, principal = probe_engine(worker, Limits(seconds=0.15, task_seconds=2))
    result = asyncio.run(engine.advance(principal, submit(engine, principal)))
    assert result.state == State.FAILED and result.steps["probe"] == State.FAILED
    assert worker.calls == 1
    assert any(event.code == "execution_timeout" for event in result.events)


def test_provider_output_cannot_create_tools_or_select_tenant() -> None:
    class AdversarialProvider:
        async def classify(self, objective: str, budget: ModelBudget) -> ModelReply:
            return ModelReply("weekly_report; connector=foreign", 1, 1, Decimal(0), True)

    base = business_registry(FakeProvider())
    engine = WorkflowEngine(Registry(Manager(AdversarialProvider()), base.workers))
    result = asyncio.run(engine.advance(ALPHA, submit(engine)))
    assert result.state == State.FAILED and not result.steps
    assert "connector=foreign" not in repr(result.events)


@pytest.mark.parametrize(
    ("field", "finding"),
    [
        ("source", Finding.SOURCE),
        ("orders", Finding.METRIC),
        ("kind", Finding.SCHEMA),
        ("week", Finding.PERIOD),
    ],
)
def test_independent_reviewer_requires_evidence(field: str, finding: Finding) -> None:
    class BadReport:
        async def run(
            self,
            request: TaskRequest,
            inputs: Mapping[str, TaskResult],
            revision: int,
        ) -> TaskResult:
            draft = await ReportingWorker().run(request, inputs, revision)
            if field == "source":
                draft.sources = ["weekly-b"]
            elif field == "orders":
                draft.output[field] += 1
            else:
                draft.output[field] = "unsupported"
            return draft

    base = business_registry(FakeProvider())
    engine = WorkflowEngine(
        Registry(base.manager, {**base.workers, "reporting": BadReport()}), Limits(corrections=0)
    )
    result = asyncio.run(engine.advance(ALPHA, submit(engine)))
    assert result.state == State.FAILED and result.report is None
    assert finding in {code for event in result.events for code in event.findings}
