"""Provider-neutral contracts shared by orchestration, agents, and integrations."""

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class AgentName(StrEnum):
    MANAGER = "manager"
    DATA = "data"
    SALES = "sales"
    FINANCE = "finance"
    MARKETING = "marketing"
    REPORTING = "reporting"
    REVIEWER = "reviewer"


class TaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"


class TaskRequest(BaseModel):
    task_id: UUID = Field(default_factory=uuid4)
    tenant_id: str = Field(min_length=1)
    requested_by: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    preferred_agents: list[AgentName] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TaskResult(BaseModel):
    task_id: UUID
    tenant_id: str
    status: TaskStatus
    agent: AgentName
    output: dict[str, Any] = Field(default_factory=dict)
    sources: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Agent(Protocol):
    name: AgentName

    async def execute(self, request: TaskRequest) -> TaskResult: ...


class IntegrationAdapter(Protocol):
    """Boundary for REST, MCP, webhook, or customer-specific adapters."""

    async def healthcheck(self) -> bool: ...

    async def fetch(self, resource: str, parameters: dict[str, Any]) -> dict[str, Any]: ...
