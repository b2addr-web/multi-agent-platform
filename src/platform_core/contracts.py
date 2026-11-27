"""Provider-neutral contracts shared by orchestration, agents, and integrations."""

from datetime import datetime, timezone
from enum import StrEnum
from typing import Annotated, Any, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, StringConstraints

TenantId = Annotated[str, StringConstraints(min_length=1, pattern=r"^\S+$")]
AgentId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
SOURCE_PATTERN = r"^[a-z][a-z0-9_-]{0,47}$"
SourceId = Annotated[str, StringConstraints(pattern=SOURCE_PATTERN, max_length=48)]
WEEKLY_OBJECTIVE = (
    "Analyze company performance and generate a comprehensive weekly business report."
)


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
    task_id: UUID = Field(default_factory=uuid4, frozen=True)
    tenant_id: TenantId = Field(frozen=True)
    requested_by: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    preferred_agents: list[AgentName] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TaskResult(BaseModel):
    task_id: UUID = Field(frozen=True)
    tenant_id: TenantId = Field(frozen=True)
    status: TaskStatus
    agent: AgentName | AgentId
    output: dict[str, Any] = Field(default_factory=dict)
    sources: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def validate_for(self, request: TaskRequest) -> None:
        """Reject a result outside the request's tenant or task scope."""
        if self.tenant_id != request.tenant_id or self.task_id != request.task_id:
            raise ValueError("Result does not match request scope")


class Agent(Protocol):
    name: AgentName

    async def execute(self, request: TaskRequest) -> TaskResult: ...


class IntegrationAdapter(Protocol):
    """Boundary for REST, MCP, webhook, or customer-specific adapters."""

    async def healthcheck(self) -> bool: ...

    async def fetch(self, resource: str, parameters: dict[str, Any]) -> dict[str, Any]: ...
