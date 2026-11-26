import json
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from platform_core import __version__
from platform_core.agents import AGENT_DEFINITIONS, agent_names
from platform_core.api import app
from platform_core.contracts import AgentName, TaskRequest, TaskResult, TaskStatus

AGENTS = ("manager", "data", "sales", "finance", "marketing", "reporting", "reviewer")


def test_all_seven_agents_are_registered() -> None:
    assert tuple(agent_names()) == AGENTS
    assert all(definition.responsibility.strip() for definition in AGENT_DEFINITIONS)


@pytest.fixture
def task() -> TaskRequest:
    fixture = Path(__file__).parent / "fixtures" / "synthetic_tasks.json"
    return TaskRequest.model_validate(json.loads(fixture.read_text(encoding="utf-8"))[0])


@pytest.mark.parametrize("agent", AGENTS)
def test_result_round_trip_for_each_agent(task: TaskRequest, agent: str) -> None:
    result = TaskResult(
        task_id=task.task_id, tenant_id=task.tenant_id,
        status=TaskStatus.NEEDS_REVIEW, agent=AgentName(agent),
    )
    assert TaskResult.model_validate_json(result.model_dump_json()) == result
    assert result.completed_at.utcoffset() is not None
    result.validate_for(task)


@pytest.mark.parametrize("tenant_id", [None, "", " ", "synthetic tenant"])
def test_both_contracts_reject_invalid_tenant(task: TaskRequest, tenant_id: str | None) -> None:
    with pytest.raises(ValidationError, match="tenant_id"):
        TaskRequest.model_validate({**task.model_dump(), "tenant_id": tenant_id})
    with pytest.raises(ValidationError, match="tenant_id"):
        TaskResult.model_validate({
            "task_id": task.task_id, "tenant_id": tenant_id, "status": "succeeded", "agent": "data"
        })


@pytest.mark.parametrize("scope", ["tenant_id", "task_id"])
def test_result_cannot_cross_request_scope(task: TaskRequest, scope: str) -> None:
    data = {
        "task_id": task.task_id, "tenant_id": task.tenant_id, "status": "succeeded", "agent": "data"
    }
    data[scope] = "synthetic-tenant-b" if scope == "tenant_id" else uuid4()
    with pytest.raises(ValueError, match="request scope"):
        TaskResult.model_validate(data).validate_for(task)


def test_request_scope_is_frozen(task: TaskRequest) -> None:
    with pytest.raises(ValidationError, match="frozen"):
        setattr(task, "tenant_id", "synthetic-tenant-b")


def test_core_imports_without_provider_or_connector() -> None:
    subprocess.run(
        [sys.executable, "-I", "-c", """
import sys
for module in ('agents', 'openai', 'mcp', 'sqlalchemy', 'asyncpg'):
    sys.modules[module] = None
from platform_core import agents, api, contracts
"""],
        check=True,
        timeout=15,
    )


def test_health_endpoint() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__, "agents": list(AGENTS)}


def test_openapi_only_exposes_health_route() -> None:
    client = TestClient(app)
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert set(response.json()["paths"]) == {"/health"}
    assert client.get("/docs").status_code == 200
    assert client.get("/tasks").status_code == 404
