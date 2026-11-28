"""Bounded, process-local DAG execution with explicit tenant and agent checks."""

import asyncio
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from time import monotonic
from types import MappingProxyType
from typing import Protocol
from uuid import UUID, uuid4

from .contracts import AgentName, TaskRequest, TaskResult, TaskStatus
from .providers import ModelBudget, ModelBudgetExceeded, ModelReply


class State(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING = "waiting_approval"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"
    RETRYING = "retrying"
    CORRECTION = "correction"


class TransientError(Exception):
    """A read-only worker can explicitly request a bounded retry."""


class ScopeError(Exception):
    """A trusted boundary refused an out-of-scope operation."""


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    actor_id: str
    agents: frozenset[str]
    can_approve: bool = False


@dataclass(frozen=True)
class Limits:
    tasks: int = 16
    attempts: int = 3
    corrections: int = 1
    parallel: int = 4
    seconds: float = 20
    task_seconds: float = 4
    model_tokens: int = 4096
    model_output_tokens: int = 32
    estimated_usd: Decimal = Decimal("0.10")


@dataclass(frozen=True)
class Step:
    id: str
    agent: str
    needs: tuple[str, ...] = ()
    approval: bool = False
    corrects: str | None = None


@dataclass(frozen=True)
class Plan:
    steps: tuple[Step, ...]
    deliverable: str


class Planner(Protocol):
    async def plan(self, objective: str, budget: ModelBudget) -> tuple[Plan, ModelReply]: ...


class Worker(Protocol):
    async def run(
        self,
        request: TaskRequest,
        inputs: Mapping[str, TaskResult],
        revision: int,
    ) -> TaskResult: ...


class Registry:
    def __init__(self, manager: Planner, workers: Mapping[str, Worker]) -> None:
        if AgentName.MANAGER in workers:
            raise ValueError("Manager is registered as planner")
        self.manager = manager
        self.workers: Mapping[str, Worker] = MappingProxyType(dict(workers))


class Finding(StrEnum):
    SOURCE = "unverified_source"
    SCHEMA = "report_schema_mismatch"
    PERIOD = "period_or_currency_mismatch"
    METRIC = "unsupported_metric"
    PROFIT = "profit_mismatch"
    CLAIM = "unsupported_or_conflicting_claim"


@dataclass(frozen=True)
class AuditEvent:
    execution_id: UUID
    tenant_id: str
    actor_id: str
    task_id: UUID
    agent_id: str
    state: State
    duration_seconds: float = 0
    code: str | None = None
    usage: ModelReply | None = None
    findings: tuple[Finding, ...] = ()


@dataclass(frozen=True)
class Snapshot:
    id: UUID
    state: State
    steps: dict[str, State]
    approvals: tuple[str, ...]
    events: tuple[AuditEvent, ...]
    report: TaskResult | None


@dataclass
class _Run:
    id: UUID
    request: TaskRequest
    principal: Principal
    deadline: float
    state: State = State.PENDING
    plan: Plan | None = None
    steps: dict[str, State] = field(default_factory=dict)
    task_ids: dict[str, UUID] = field(default_factory=dict)
    results: dict[str, TaskResult] = field(default_factory=dict)
    approved: set[str] = field(default_factory=set)
    events: list[AuditEvent] = field(default_factory=list)
    runner: asyncio.Task[object] | None = None
    revision: int = 0
    attempts: dict[str, int] = field(default_factory=dict)


class WorkflowEngine:
    """Internal single-event-loop engine. Workers are trusted, async, read-only code."""

    def __init__(self, registry: Registry, limits: Limits = Limits()) -> None:
        self.registry = registry
        self.limits = limits
        if (
            min(limits.tasks, limits.attempts, limits.parallel, limits.model_output_tokens) < 1
            or limits.corrections < 0
            or any(not math.isfinite(s) or s <= 0 for s in (limits.seconds, limits.task_seconds))
            or limits.model_tokens < limits.model_output_tokens
            or not limits.estimated_usd.is_finite()
            or limits.estimated_usd < 0
        ):
            raise ValueError("Invalid workflow limits")
        self._runs: dict[UUID, _Run] = {}
        self._keys: dict[tuple[str, str, str], UUID] = {}

    def submit(self, principal: Principal, request: TaskRequest, key: str) -> UUID:
        if (
            principal.tenant_id != request.tenant_id
            or principal.actor_id != request.requested_by
            or AgentName.MANAGER not in principal.agents
        ):
            raise ScopeError("Execution denied")
        if not 1 <= len(key) <= 128 or not 1 <= len(request.objective.strip()) <= 1000:
            raise ValueError("Invalid idempotency key or objective")
        objective = request.objective.strip()
        scope = (principal.tenant_id, principal.actor_id, key)
        if existing := self._keys.get(scope):
            if self._runs[existing].request.objective != objective:
                raise ValueError("Idempotency key conflicts with an existing objective")
            return existing
        run_id = uuid4()
        # Rebuild from trusted identity. User metadata and agent selections never grant access.
        clean = TaskRequest(
            tenant_id=principal.tenant_id,
            requested_by=principal.actor_id,
            objective=objective,
        )
        self._runs[run_id] = _Run(run_id, clean, principal, monotonic() + self.limits.seconds)
        self._keys[scope] = run_id
        self._event(
            self._runs[run_id], AgentName.MANAGER, clean.task_id, State.PENDING, code="submitted"
        )
        return run_id

    def _get(self, principal: Principal, execution_id: UUID, *, approval: bool = False) -> _Run:
        run = self._runs.get(execution_id)
        if (
            run is None
            or run.principal.tenant_id != principal.tenant_id
            or (approval and not principal.can_approve)
            or (not approval and run.principal.actor_id != principal.actor_id)
        ):
            raise ScopeError("Execution unavailable")
        return run

    def _event(
        self,
        run: _Run,
        agent: str,
        task_id: UUID,
        state: State,
        *,
        duration: float = 0,
        code: str | None = None,
        usage: ModelReply | None = None,
        findings: tuple[Finding, ...] = (),
        actor_id: str | None = None,
    ) -> None:
        # Only counters are kept. Provider text and worker exception messages stay out of audit.
        if usage is not None:
            usage = ModelReply(
                "", usage.input_tokens, usage.output_tokens, usage.estimated_usd, usage.simulated
            )
        run.events.append(
            AuditEvent(
                run.id,
                run.principal.tenant_id,
                actor_id or run.principal.actor_id,
                task_id,
                agent,
                state,
                duration,
                code,
                usage,
                findings,
            )
        )

    def _finish(self, run: _Run, state: State, code: str | None = None) -> None:
        run.state = state
        if run.plan:
            for step in run.plan.steps:
                previous = run.steps[step.id]
                if previous in (State.PENDING, State.WAITING, State.RUNNING, State.RETRYING):
                    final = state if previous in (State.RUNNING, State.RETRYING) else State.SKIPPED
                    run.steps[step.id] = final
                    self._event(run, step.agent, run.task_ids[step.id], final, code=code)
        self._event(run, AgentName.MANAGER, run.request.task_id, state, code=code)

    def snapshot(self, principal: Principal, execution_id: UUID) -> Snapshot:
        run = self._get(principal, execution_id)
        report = (
            run.results[run.plan.deliverable] if run.plan and run.state == State.SUCCEEDED else None
        )
        approvals = tuple(step for step, state in run.steps.items() if state == State.WAITING)
        return Snapshot(
            run.id,
            run.state,
            dict(run.steps),
            approvals,
            tuple(run.events),
            report.model_copy(deep=True) if report else None,
        )

    def decide(
        self, principal: Principal, execution_id: UUID, step_id: str, approved: bool
    ) -> None:
        run = self._get(principal, execution_id, approval=True)
        if run.state != State.WAITING or run.steps.get(step_id) != State.WAITING:
            raise ValueError("Approval gate unavailable")
        if monotonic() >= run.deadline:
            self._finish(run, State.FAILED, "execution_timeout")
            return
        if not approved:
            self._event(
                run,
                AgentName.MANAGER,
                run.task_ids[step_id],
                State.FAILED,
                code="approval_denied",
                actor_id=principal.actor_id,
            )
            self._finish(run, State.FAILED, "approval_denied")
            return
        run.approved.add(step_id)
        run.steps[step_id] = State.PENDING
        self._event(
            run,
            AgentName.MANAGER,
            run.task_ids[step_id],
            State.PENDING,
            code="approval_granted",
            actor_id=principal.actor_id,
        )

    def cancel(self, principal: Principal, execution_id: UUID) -> None:
        run = self._get(principal, execution_id)
        if run.state in (State.PENDING, State.WAITING, State.RUNNING):
            self._finish(run, State.CANCELLED, "cancelled")
            if run.runner:
                run.runner.cancel()

    def _validate(self, plan: Plan, principal: Principal) -> None:
        steps = {step.id: step for step in plan.steps}
        if (
            len(steps) != len(plan.steps)
            or len(steps) > self.limits.tasks
            or plan.deliverable not in steps
        ):
            raise ValueError("Invalid plan size or deliverable")
        for step in plan.steps:
            if (
                not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", step.id)
                or not set(step.needs) <= steps.keys()
            ):
                raise ValueError("Invalid step or dependency")
            if step.agent not in principal.agents or step.agent not in self.registry.workers:
                raise ScopeError("Agent denied")
        remaining = set(steps)
        while remaining:
            ready = {key for key in remaining if not remaining.intersection(steps[key].needs)}
            if not ready:
                raise ValueError("Circular dependencies")
            remaining -= ready
        reviewers = [step for step in plan.steps if step.corrects is not None]
        if reviewers:
            if len(reviewers) != 1:
                raise ValueError("Only one correction gate per plan")
            reviewer = reviewers[0]
            if (
                reviewer.agent != AgentName.REVIEWER
                or reviewer.corrects != plan.deliverable
                or plan.deliverable not in reviewer.needs
                or any(plan.deliverable in step.needs for step in plan.steps if step != reviewer)
                or any(reviewer.id in step.needs for step in plan.steps)
            ):
                raise ValueError("Invalid correction gate")
        if steps[plan.deliverable].agent == AgentName.REPORTING and not reviewers:
            raise ValueError("Reporting requires independent review")

    async def advance(self, principal: Principal, execution_id: UUID) -> Snapshot:
        run = self._get(principal, execution_id)
        if run.runner or run.state in (State.SUCCEEDED, State.FAILED, State.CANCELLED):
            return self.snapshot(principal, execution_id)
        run.runner = asyncio.current_task()
        run.state = State.RUNNING
        started = monotonic()
        try:
            async with asyncio.timeout(max(0, run.deadline - started)):
                if started >= run.deadline:
                    raise TimeoutError
                if run.plan is None:
                    await self._plan(run, principal)
                if run.plan is not None:
                    await self._dispatch(run, principal, run.plan)
        except TimeoutError:
            self._finish(run, State.FAILED, "execution_timeout")
        except ScopeError:
            self._finish(run, State.FAILED, "scope_denied")
        except ModelBudgetExceeded:
            self._finish(run, State.FAILED, "model_budget")
        except asyncio.CancelledError:
            if run.state != State.CANCELLED:
                self._finish(run, State.CANCELLED, "interrupted")
                raise
        except Exception:
            self._finish(run, State.FAILED, "invalid_plan_or_execution")
        finally:
            run.runner = None
            self._event(
                run,
                AgentName.MANAGER,
                run.request.task_id,
                run.state,
                duration=monotonic() - started,
            )
        return self.snapshot(principal, execution_id)

    async def _plan(self, run: _Run, principal: Principal) -> None:
        if AgentName.MANAGER not in principal.agents:
            raise ScopeError("Planner denied")
        started = monotonic()
        plan, usage = await self.registry.manager.plan(
            run.request.objective,
            ModelBudget(
                self.limits.model_tokens, self.limits.model_output_tokens, self.limits.estimated_usd
            ),
        )
        self._event(
            run,
            AgentName.MANAGER,
            run.request.task_id,
            State.RUNNING,
            duration=monotonic() - started,
            code="model_usage",
            usage=usage,
        )
        if (
            usage.input_tokens < 0
            or not 0 <= usage.output_tokens <= self.limits.model_output_tokens
            or usage.input_tokens + usage.output_tokens > self.limits.model_tokens
            or not usage.estimated_usd.is_finite()
            or not 0 <= usage.estimated_usd <= self.limits.estimated_usd
        ):
            self._finish(run, State.FAILED, "model_budget")
            return
        self._validate(plan, run.principal)
        run.plan = plan
        run.steps = {step.id: State.PENDING for step in plan.steps}
        run.task_ids = {step.id: uuid4() for step in plan.steps}

    async def _dispatch(self, run: _Run, principal: Principal, plan: Plan) -> None:
        while any(state == State.PENDING for state in run.steps.values()):
            ready = [
                step
                for step in plan.steps
                if run.steps[step.id] == State.PENDING
                and all(run.steps[need] == State.SUCCEEDED for need in step.needs)
            ]
            if not ready:
                break
            for step in ready:
                if step.approval and step.id not in run.approved:
                    run.steps[step.id] = State.WAITING
                    self._event(run, step.agent, run.task_ids[step.id], State.WAITING)
            runnable = [step for step in ready if run.steps[step.id] == State.PENDING]
            if not runnable:
                break
            batch = runnable[: self.limits.parallel]
            if any(step.agent not in principal.agents for step in batch):
                raise ScopeError("Agent denied")
            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(self._execute(run, step)) for step in batch]
            for step, task in zip(batch, tasks, strict=True):
                result = task.result()
                if result is None:
                    self._finish(run, State.FAILED, "step_failed")
                    return
                if result.status == TaskStatus.NEEDS_REVIEW:
                    target = step.corrects
                    if (
                        target is None
                        or run.revision >= self.limits.corrections
                        or run.attempts.get(target, 0) >= self.limits.attempts
                        or run.attempts[step.id] >= self.limits.attempts
                    ):
                        run.steps[step.id] = State.FAILED
                        self._event(
                            run,
                            step.agent,
                            run.task_ids[step.id],
                            State.FAILED,
                            code="review_rejected",
                        )
                        self._finish(run, State.FAILED, "review_rejected")
                        return
                    run.revision += 1
                    run.steps[target] = run.steps[step.id] = State.PENDING
                    del run.results[target]
                    self._event(
                        run,
                        step.agent,
                        run.task_ids[step.id],
                        State.CORRECTION,
                        code="revision_requested",
                    )
        if State.WAITING in run.steps.values():
            run.state = State.WAITING
        elif all(state == State.SUCCEEDED for state in run.steps.values()):
            self._finish(run, State.SUCCEEDED)
        else:
            self._finish(run, State.FAILED, "blocked_dependencies")

    async def _execute(self, run: _Run, step: Step) -> TaskResult | None:
        task_id = run.task_ids[step.id]
        request = TaskRequest(
            task_id=task_id,
            tenant_id=run.principal.tenant_id,
            requested_by=run.principal.actor_id,
            objective=run.request.objective,
        )
        while run.attempts.get(step.id, 0) < self.limits.attempts:
            run.attempts[step.id] = run.attempts.get(step.id, 0) + 1
            run.steps[step.id] = State.RUNNING
            self._event(run, step.agent, task_id, State.RUNNING)
            start = monotonic()
            retry = False
            try:
                async with asyncio.timeout(self.limits.task_seconds):
                    result = await self.registry.workers[step.agent].run(
                        request.model_copy(deep=True),
                        {need: run.results[need].model_copy(deep=True) for need in step.needs},
                        run.revision,
                    )
                result.validate_for(request)
                if result.agent != step.agent:
                    raise ScopeError("Worker identity mismatch")
                if result.status in (TaskStatus.SUCCEEDED, TaskStatus.NEEDS_REVIEW):
                    state = (
                        State.SUCCEEDED
                        if result.status == TaskStatus.SUCCEEDED
                        else State.CORRECTION
                    )
                    run.steps[step.id] = state
                    if state == State.SUCCEEDED:
                        run.results[step.id] = result.model_copy(deep=True)
                    raw = result.output.get("findings")
                    findings = (
                        tuple(code for code in Finding if code in raw)
                        if step.corrects is not None and isinstance(raw, list)
                        else ()
                    )
                    self._event(
                        run,
                        step.agent,
                        task_id,
                        state,
                        duration=monotonic() - start,
                        findings=findings,
                    )
                    return result
                code = "unsuccessful_result"
            except (TransientError, TimeoutError) as exc:
                retry = run.attempts[step.id] < self.limits.attempts
                code = "task_timeout" if isinstance(exc, TimeoutError) else "transient_error"
            except (ScopeError, ValueError):
                code = "invalid_scope_or_payload"
            except Exception:
                code = "worker_error"
            state = State.RETRYING if retry else State.FAILED
            run.steps[step.id] = state
            self._event(run, step.agent, task_id, state, duration=monotonic() - start, code=code)
            if not retry:
                return None
        return None
