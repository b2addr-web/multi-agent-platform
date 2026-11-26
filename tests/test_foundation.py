from fastapi.testclient import TestClient

from platform_core.agents import agent_names
from platform_core.api import app
from platform_core.contracts import AgentName, TaskRequest


def test_all_seven_agents_are_registered() -> None:
    assert agent_names() == tuple(AgentName)


def test_task_contract_is_tenant_scoped() -> None:
    request = TaskRequest(tenant_id="synthetic-tenant", requested_by="test-user", objective="demo")
    assert request.tenant_id == "synthetic-tenant"
    assert request.task_id


def test_health_endpoint() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
