"""Run with python -m platform_core.demo. All inputs are synthetic."""

import asyncio
import json

from pydantic import JsonValue

from .agents import agent_names
from .business import WEEKLY_OBJECTIVE, ReportingWorker, business_registry
from .contracts import TaskRequest
from .providers import FakeProvider
from .workflow import Principal, ScopeError, WorkflowEngine


async def demo_results() -> list[dict[str, JsonValue]]:
    results: list[dict[str, JsonValue]] = []
    agents = frozenset(str(name) for name in agent_names())
    alpha = Principal("synthetic-a", "demo-user", agents)
    beta = Principal("synthetic-b", "demo-user", agents)
    engine = WorkflowEngine(business_registry(FakeProvider()))
    execution_id = None
    for principal, engine_for_run, label in (
        (alpha, engine, "alpha_normal"),
        (beta, engine, "beta_normal"),
        (
            alpha,
            WorkflowEngine(
                business_registry(FakeProvider(), reporting=ReportingWorker(inject_error=True))
            ),
            "alpha_corrected",
        ),
    ):
        run_id = engine_for_run.submit(
            principal,
            TaskRequest(
                tenant_id=principal.tenant_id,
                requested_by=principal.actor_id,
                objective=WEEKLY_OBJECTIVE,
            ),
            "weekly",
        )
        result = await engine_for_run.advance(principal, run_id)
        if label == "alpha_normal":
            execution_id = run_id
        usage = next(event.usage for event in result.events if event.usage is not None)
        results.append(
            {
                "scenario": label,
                "state": result.state,
                "agents": list(dict.fromkeys(event.agent_id for event in result.events)),
                "findings": [finding for event in result.events for finding in event.findings],
                "revisions": sum(event.code == "revision_requested" for event in result.events),
                "sources": [source for source in result.report.sources] if result.report else [],
                "report": result.report.output if result.report else None,
                "model_usage": {
                    "simulated": usage.simulated,
                    "input": usage.input_tokens,
                    "output": usage.output_tokens,
                    "usd": str(usage.estimated_usd),
                },
            }
        )
    assert execution_id is not None
    try:
        engine.snapshot(beta, execution_id)
    except ScopeError:
        results.append({"scenario": "beta_reads_alpha", "state": "denied"})
    else:
        raise RuntimeError("Cross-tenant access should be denied")
    return results


async def main() -> None:
    for result in await demo_results():
        print(json.dumps(result))


if __name__ == "__main__":
    asyncio.run(main())
