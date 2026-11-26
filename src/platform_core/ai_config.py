"""Operator configuration for optional model calls and authorized local snapshots."""

import tomllib
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .business import WeeklyRow
from .contracts import AgentName
from .data_hub import load_hub
from .data_schema import HubSettings, HubSnapshot
from .mcp_sources import load_sources
from .model_transport import ProviderName, resolve_endpoint


class Mode(StrEnum):
    DETERMINISTIC = "deterministic"
    LOCAL = "local-ai"
    CLOUD = "cloud-ai"
    SIMULATED = "simulated"


class AISettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Mode = Mode.DETERMINISTIC
    provider: ProviderName | None = None
    model: str = ""
    endpoint: str | None = None
    share_aggregates: bool = False
    instructions_dir: Path | None = None
    max_context_tokens: Annotated[int, Field(ge=256, le=32768)] = 4096
    max_total_tokens: Annotated[int, Field(ge=256, le=100000)] = 16000
    max_output_tokens: Annotated[int, Field(ge=16, le=1024)] = 96
    timeout_seconds: Annotated[float, Field(gt=0, le=60, allow_inf_nan=False)] = 25
    run_timeout_seconds: Annotated[float, Field(gt=0, le=180, allow_inf_nan=False)] = 150
    retries: Annotated[int, Field(ge=0, le=2)] = 0

    @model_validator(mode="after")
    def validate_mode(self) -> Self:
        if not self.max_output_tokens < self.max_context_tokens <= self.max_total_tokens:
            raise ValueError("Invalid model budget")
        if self.mode == Mode.DETERMINISTIC:
            if self.provider is not None or self.model or self.endpoint is not None:
                raise ValueError("Deterministic mode does not accept a provider")
        elif self.mode == Mode.SIMULATED:
            if self.provider != ProviderName.FAKE or self.endpoint is not None:
                raise ValueError("Simulated mode requires the fake provider")
        elif self.mode == Mode.LOCAL:
            if self.provider != ProviderName.OLLAMA:
                raise ValueError("Local AI requires Ollama")
            resolve_endpoint(self.provider, self.model, self.endpoint)
        elif self.mode == Mode.CLOUD:
            if (
                self.provider is None
                or self.provider in {ProviderName.OLLAMA, ProviderName.FAKE}
                or not self.share_aggregates
            ):
                raise ValueError("Cloud AI requires explicit aggregate-sharing consent")
            resolve_endpoint(self.provider, self.model, self.endpoint)
        return self


class SourceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    root: Path | None = None
    entries: tuple[str, ...] = ()


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ai: AISettings = Field(default_factory=AISettings)
    sources: SourceSettings = Field(default_factory=SourceSettings)
    hub: HubSettings | None = None


def _read_config(path: Path) -> tuple[Config, Path, AISettings]:
    with path.open("rb") as stream:
        payload = stream.read(32769)
    if len(payload) > 32768:
        raise ValueError("Configuration exceeds 32 KiB")
    parent = path.resolve().parent
    config = Config.model_validate(tomllib.loads(payload.decode("utf-8")))
    instructions = config.ai.instructions_dir
    settings = config.ai.model_copy(
        update={"instructions_dir": parent / instructions if instructions is not None else None}
    )
    return config, parent, settings


def _legacy(config: Config, parent: Path) -> dict[str, WeeklyRow]:
    root = parent / config.sources.root if config.sources.root is not None else None
    return load_sources(root, config.sources.entries)


def load_config(path: Path) -> tuple[AISettings, dict[str, WeeklyRow]]:
    config, parent, settings = _read_config(path)
    if config.hub is not None:
        raise ValueError("Hub configuration requires the async loader")
    return settings, _legacy(config, parent)


async def runtime_config(
    path: Path,
) -> tuple[AISettings, dict[str, WeeklyRow], HubSnapshot | None]:
    config, parent, settings = _read_config(path)
    if config.hub is None:
        return settings, _legacy(config, parent), None
    if config.sources.entries or config.sources.root is not None:
        raise ValueError("Choose either the source list or the hub")
    hub = await load_hub(config.hub, parent)
    return settings, {hub.id: hub.row} if hub.row is not None else {}, hub


def load_instructions(directory: Path | None) -> dict[AgentName, str]:
    location = directory or Path(__file__).with_name("instructions")
    texts: dict[AgentName, str] = {}
    for role in AgentName:
        with (location / f"{role.value}.md").open("rb") as stream:
            payload = stream.read(4097)
        if not 0 < len(payload) <= 4096:
            raise ValueError("Each role instruction must be between 1 and 4096 bytes")
        texts[role] = payload.decode("utf-8")
    return texts
