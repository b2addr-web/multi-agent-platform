from fastapi import FastAPI
from pydantic import BaseModel

from . import __version__
from .agents import agent_names
from .contracts import AgentName

app = FastAPI(title="Enterprise Multi-Agent AI Platform", version=__version__)


class HealthStatus(BaseModel):
    status: str
    version: str
    agents: tuple[AgentName, ...]


@app.get("/health", tags=["system"])
async def health() -> HealthStatus:
    return HealthStatus(status="ok", version=__version__, agents=agent_names())
