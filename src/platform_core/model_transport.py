"""Tool-free structured model calls over explicitly selected REST protocols."""

import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Protocol
from urllib.parse import urlsplit

from .json_input import load_json
from .providers import ModelReply


class ProviderName(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    OLLAMA = "ollama"
    COMPATIBLE = "openai-compatible"
    FAKE = "fake"


class ModelFailure(Exception):
    """Sanitized failure at the model boundary."""


class RetryableModelFailure(ModelFailure):
    """Call rejected before a usable response was produced."""


@dataclass(frozen=True)
class StructuredRequest:
    instructions: str
    data: dict[str, object]
    choices: tuple[str, ...]
    max_output_tokens: int

    def schema(self) -> dict[str, object]:
        return {
            "type": "object",
            "properties": {"choice": {"type": "string", "enum": list(self.choices)}},
            "required": ["choice"],
            "additionalProperties": False,
        }


class StructuredProvider(Protocol):
    async def complete(self, request: StructuredRequest) -> ModelReply: ...


class FakeStructuredProvider:
    async def complete(self, request: StructuredRequest) -> ModelReply:
        return ModelReply(json.dumps({"choice": request.choices[0]}), 16, 8, Decimal(0), True)


_REMOTE = {
    ProviderName.OPENAI: ("https://api.openai.com/v1/chat/completions", "OPENAI_API_KEY"),
    ProviderName.ANTHROPIC: ("https://api.anthropic.com/v1/messages", "ANTHROPIC_API_KEY"),
    ProviderName.GEMINI: (
        "https://generativelanguage.googleapis.com/v1beta/models/",
        "GEMINI_API_KEY",
    ),
}
_MAX_RESPONSE_BYTES = 128 * 1024


def resolve_endpoint(provider: ProviderName, model: str, endpoint: str | None) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", model):
        raise ValueError("Invalid model identifier")
    if provider in _REMOTE:
        if endpoint is not None:
            raise ValueError("Vendor endpoint is fixed")
        base, _ = _REMOTE[provider]
        if provider == ProviderName.GEMINI:
            if not re.fullmatch(r"[A-Za-z0-9._-]+", model):
                raise ValueError("Invalid Gemini model identifier")
            return f"{base}{model}:generateContent"
        return base
    if provider == ProviderName.OLLAMA:
        if model.endswith("-cloud") or model.endswith(":cloud"):
            raise ValueError("Ollama requires a local model tag")
        endpoint = endpoint or "http://127.0.0.1:11434"
        parts = urlsplit(endpoint)
        if (
            parts.scheme != "http"
            or parts.hostname not in {"127.0.0.1", "::1"}
            or parts.path not in {"", "/"}
        ):
            raise ValueError("Ollama requires an HTTP loopback origin")
        suffix = "/api/chat"
    elif provider == ProviderName.COMPATIBLE and endpoint:
        parts = urlsplit(endpoint)
        if parts.scheme != "https" or not parts.hostname:
            raise ValueError("A compatible cloud endpoint requires HTTPS")
        suffix = "/chat/completions"
    else:
        raise ValueError("Missing provider endpoint")
    if (
        not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or "\\" in endpoint
        or any(c.isspace() for c in endpoint)
    ):
        raise ValueError("Invalid provider endpoint")
    _ = parts.port  # Reject malformed ports before constructing a client.
    return endpoint.rstrip("/") + suffix


@dataclass(frozen=True)
class RestProvider:
    provider: ProviderName
    model: str
    endpoint: str | None
    timeout_seconds: float
    api_key: str | None = field(default=None, repr=False)

    def _request(self, request: StructuredRequest) -> tuple[dict[str, str], dict[str, object]]:
        # The inner JSON is prompt text. Preserve Arabic characters instead of
        # making the model interpret literal Unicode escape sequences.
        data = json.dumps(request.data, ensure_ascii=False, separators=(",", ":"))
        user = {"role": "user", "content": data}
        schema = request.schema()
        maximum = request.max_output_tokens
        key = self.api_key or ""
        if self.provider == ProviderName.ANTHROPIC:
            return {"x-api-key": key, "anthropic-version": "2023-06-01"}, {
                "model": self.model,
                "system": request.instructions,
                "messages": [user],
                "max_tokens": maximum,
                "output_config": {"format": {"type": "json_schema", "schema": schema}},
            }
        if self.provider == ProviderName.GEMINI:
            return {"x-goog-api-key": key}, {
                "systemInstruction": {"parts": [{"text": request.instructions}]},
                "contents": [{"role": "user", "parts": [{"text": data}]}],
                "generationConfig": {
                    "maxOutputTokens": maximum,
                    "responseMimeType": "application/json",
                    "responseJsonSchema": schema,
                },
            }
        messages = [{"role": "system", "content": request.instructions}, user]
        if self.provider == ProviderName.OLLAMA:
            return {}, {
                "model": self.model,
                "messages": messages,
                "stream": False,
                "think": False,
                "format": schema,
                "options": {"num_predict": maximum, "temperature": 0},
            }
        body: dict[str, object] = {
            "model": self.model,
            "messages": messages,
            "max_completion_tokens": maximum,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "agent_choice", "strict": True, "schema": schema},
            },
        }
        if self.provider == ProviderName.OPENAI:
            body["store"] = False
        return {"Authorization": f"Bearer {key}"}, body

    def _response(self, body: bytes) -> ModelReply:
        try:
            value = load_json(body)
            if not isinstance(value, dict):
                raise ValueError
            if self.provider == ProviderName.ANTHROPIC:
                if value["stop_reason"] != "end_turn":
                    raise ValueError
                parts = value["content"]
                if len(parts) != 1 or parts[0]["type"] != "text":
                    raise ValueError
                text = parts[0]["text"]
                incoming, outgoing = (value["usage"][k] for k in ("input_tokens", "output_tokens"))
            elif self.provider == ProviderName.GEMINI:
                (candidate,) = value["candidates"]
                if candidate["finishReason"] != "STOP":
                    raise ValueError
                (part,) = candidate["content"]["parts"]
                if set(part) != {"text"}:
                    raise ValueError
                text = part["text"]
                usage = value["usageMetadata"]
                incoming, outgoing = usage["promptTokenCount"], usage["candidatesTokenCount"]
                outgoing += usage.get("thoughtsTokenCount", 0)
            elif self.provider == ProviderName.OLLAMA:
                if value["done"] is not True or value["done_reason"] != "stop":
                    raise ValueError
                message = value["message"]
                if message.get("tool_calls"):
                    raise ValueError
                text = message["content"]
                incoming, outgoing = value["prompt_eval_count"], value["eval_count"]
            else:
                (choice,) = value["choices"]
                message = choice["message"]
                if (
                    choice["finish_reason"] != "stop"
                    or message.get("tool_calls")
                    or message.get("function_call")
                    or message.get("refusal")
                ):
                    raise ValueError
                text = message["content"]
                incoming, outgoing = (
                    value["usage"][key] for key in ("prompt_tokens", "completion_tokens")
                )
            if not isinstance(text, str) or not all(
                type(tokens) is int and tokens >= 0 for tokens in (incoming, outgoing)
            ):
                raise ValueError
            return ModelReply(text, incoming, outgoing, Decimal(0), False)
        except (TypeError, ValueError, KeyError, AttributeError, IndexError, RecursionError):
            raise ModelFailure("invalid_provider_response") from None

    async def complete(self, request: StructuredRequest) -> ModelReply:
        try:
            import httpx
        except ImportError:
            raise ModelFailure("install_ai_extra") from None
        endpoint = resolve_endpoint(self.provider, self.model, self.endpoint)
        if self.provider != ProviderName.OLLAMA and not self.api_key:
            raise ModelFailure("provider_key_missing")
        headers, payload = self._request(request)
        headers["Accept-Encoding"] = "identity"
        try:
            async with (
                asyncio.timeout(self.timeout_seconds),
                httpx.AsyncClient(trust_env=False, follow_redirects=False) as client,
                client.stream("POST", endpoint, headers=headers, json=payload) as response,
            ):
                if response.status_code in {429, 502, 503, 504, 529}:
                    raise RetryableModelFailure("provider_unavailable")
                if response.status_code != 200:
                    raise ModelFailure("provider_request_rejected")
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise ModelFailure("provider_response_encoding")
                body = bytearray()
                # Transport normally exposes raw chunks. Mock transports can return a read body.
                chunks = response.aiter_bytes if response.is_stream_consumed else response.aiter_raw
                async for chunk in chunks(chunk_size=8192):
                    body.extend(chunk)
                    if len(body) > _MAX_RESPONSE_BYTES:
                        raise ModelFailure("provider_response_too_large")
        except (TimeoutError, httpx.TimeoutException):
            raise RetryableModelFailure("model_timeout") from None
        except (httpx.ConnectError, httpx.RemoteProtocolError):
            raise RetryableModelFailure("provider_unavailable") from None
        except httpx.HTTPError:
            raise ModelFailure("provider_transport_error") from None
        return self._response(bytes(body))


def make_provider(
    provider: ProviderName,
    model: str,
    endpoint: str | None,
    timeout_seconds: float,
) -> StructuredProvider:
    if provider == ProviderName.FAKE:
        return FakeStructuredProvider()
    resolve_endpoint(provider, model, endpoint)
    key_name = _REMOTE.get(provider, ("", "OPENAI_COMPATIBLE_API_KEY"))[1]
    key = None if provider == ProviderName.OLLAMA else os.environ.get(key_name, "").strip()
    if provider != ProviderName.OLLAMA and not key:
        raise ModelFailure("provider_key_missing")
    return RestProvider(provider, model, endpoint, timeout_seconds, key)
