"""Seven-agent registry; execution remains intentionally unimplemented in Phase 1."""

from dataclasses import dataclass

from .contracts import AgentName


@dataclass(frozen=True)
class AgentDefinition:
    name: AgentName
    responsibility: str


AGENT_DEFINITIONS = (
    AgentDefinition(AgentName.MANAGER, "routes work and tracks execution"),
    AgentDefinition(AgentName.DATA, "collects, normalizes, and organizes data"),
    AgentDefinition(AgentName.SALES, "analyzes sales, customers, products, and performance"),
    AgentDefinition(AgentName.FINANCE, "analyzes revenue, costs, expenses, and profit"),
    AgentDefinition(AgentName.MARKETING, "analyzes campaigns and social channels"),
    AgentDefinition(AgentName.REPORTING, "produces professional reports and export artifacts"),
    AgentDefinition(AgentName.REVIEWER, "validates figures, sources, and acceptance criteria"),
)


def agent_names() -> tuple[AgentName, ...]:
    return tuple(definition.name for definition in AGENT_DEFINITIONS)
