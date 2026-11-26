from fastapi import FastAPI

from . import __version__
from .agents import agent_names

app = FastAPI(title="Enterprise Multi-Agent AI Platform", version=__version__)


@app.get("/health", tags=["system"])
async def health() -> dict[str, object]:
    return {"status": "ok", "version": __version__, "agents": [name.value for name in agent_names()]}
