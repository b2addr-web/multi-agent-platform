import asyncio
import json
from decimal import Decimal
from gzip import compress
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from platform_core.ai_config import AISettings, load_config, load_instructions
from platform_core.contracts import AgentName
from platform_core.intelligence import Intelligence, run_intelligent_report
from platform_core.model_transport import (
    FakeStructuredProvider,
    ModelFailure,
    ProviderName,
    RestProvider,
    RetryableModelFailure,
    StructuredRequest,
    make_provider,
    resolve_endpoint,
)
from platform_core.providers import ModelReply

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def simulated(**overrides: object) -> AISettings:
    return AISettings.model_validate({"mode": "simulated", "provider": "fake", **overrides})


def test_seven_roles_use_grounded_advice_without_transmitting_raw_snapshot() -> None:
    class RecordingProvider(FakeStructuredProvider):
        inputs: list[StructuredRequest]

        def __init__(self) -> None:
            self.inputs = []

        async def complete(self, request: StructuredRequest) -> ModelReply:
            self.inputs.append(request)
            return await super().complete(request)

    _, rows = load_config(EXAMPLES / "ai.toml")
    row = rows["example-weekly"].model_copy(update={"source_id": "private-source-marker"})
    provider = RecordingProvider()
    snapshot, advice = asyncio.run(run_intelligent_report(row, simulated(), provider=provider))
    assert snapshot.report and snapshot.report.output["profit_halalas"] == 430_000
    assert advice.verified and len(advice.findings) == 4
    assert [item.agent for item in advice.usage] == list(AgentName)
    assert all(item.simulated for item in advice.usage)
    assert len({request.instructions for request in provider.inputs}) == 7
    assert "private-source-marker" not in repr(provider.inputs)
    assert "2026-W47" not in repr(provider.inputs)
    for item in advice.findings:
        assert item.source_id == row.source_id
        assert item.evidence and all(
            snapshot.report.output[key] == value for key, value in item.evidence.items()
        )


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ('{"choice":"weekly_report","commands":["read"]}', "invalid_structured_output"),
        ('{"choice":"unrecognized","choice":"weekly_report"}', "invalid_structured_output"),
        ('{"choice":"grant_agent_permission"}', "unsupported_model_choice"),
        ('{"choice":"unsupported"}', "model_plan_or_workflow_failed"),
    ],
)
def test_untrusted_plan_is_rejected(payload: str, expected: str) -> None:
    class Untrusted:
        async def complete(self, request: StructuredRequest) -> ModelReply:
            return ModelReply(payload, 10, 8, Decimal(0), True)

    _, rows = load_config(EXAMPLES / "ai.toml")
    with pytest.raises(ModelFailure, match=expected):
        asyncio.run(
            run_intelligent_report(rows["example-weekly"], simulated(), provider=Untrusted())
        )


def test_reviewer_can_withhold_advice_but_cannot_edit_report() -> None:
    class Withhold(FakeStructuredProvider):
        async def complete(self, request: StructuredRequest) -> ModelReply:
            if "withhold" in request.choices:
                return ModelReply('{"choice":"withhold"}', 10, 5, Decimal(0), True)
            return await super().complete(request)

    _, rows = load_config(EXAMPLES / "ai.toml")
    snapshot, advice = asyncio.run(
        run_intelligent_report(
            rows["example-weekly"],
            simulated(),
            provider=Withhold(),
        )
    )
    assert snapshot.report and snapshot.report.output["profit_halalas"] == 430_000
    assert not advice.verified and not advice.findings and advice.lead is None


@pytest.mark.parametrize(
    ("case", "expected", "calls"),
    [
        ("context", "model_context_limit", 0),
        ("retry-budget", "model_token_budget", 1),
        ("timeout", "model_timeout", 1),
        ("over-output", "model_token_budget", 1),
    ],
)
def test_context_token_retry_and_timeout_budgets(case: str, expected: str, calls: int) -> None:
    class Probe:
        count = 0

        async def complete(self, request: StructuredRequest) -> ModelReply:
            self.count += 1
            if case == "retry-budget":
                raise RetryableModelFailure("provider_unavailable")
            if case == "timeout":
                await asyncio.sleep(1)
            return ModelReply('{"choice":"weekly_report"}', 20, 200, Decimal(0), True)

    limits: dict[str, object] = {"timeout_seconds": 0.02}
    if case == "context":
        limits.update(max_context_tokens=256, max_total_tokens=256)
    if case == "retry-budget":
        limits.update(max_context_tokens=2000, max_total_tokens=2000, retries=1)
    probe = Probe()
    session = Intelligence(simulated(**limits), probe, load_instructions(None))
    with pytest.raises(ModelFailure, match=expected):
        asyncio.run(session.choose(AgentName.MANAGER, {}, ("weekly_report", "unsupported")))
    assert probe.count == calls


@pytest.mark.parametrize(
    "settings",
    [
        {"mode": "local-ai", "provider": "openai", "model": "test"},
        {"mode": "local-ai", "provider": "ollama", "model": "test-cloud"},
        {
            "mode": "local-ai",
            "provider": "ollama",
            "model": "test",
            "endpoint": "http://127.0.0.1@remote.test:11434",
        },
        {"mode": "cloud-ai", "provider": "gemini", "model": "test"},
        {"mode": "deterministic", "provider": "openai"},
        {"api_key": "not-a-real-key"},
    ],
)
def test_configuration_rejects_implicit_network_or_credentials(settings: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AISettings.model_validate(settings)


def test_cloud_key_is_read_only_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ModelFailure, match="provider_key_missing"):
        make_provider(ProviderName.OPENAI, "test", None, 1)
    monkeypatch.setenv("OPENAI_API_KEY", "stub-only")
    provider = make_provider(ProviderName.OPENAI, "test", None, 1)
    assert isinstance(provider, RestProvider)
    assert provider.api_key == "stub-only" and "stub-only" not in repr(provider)


@pytest.mark.parametrize(
    ("name", "auth_header", "usage_path"),
    [
        (ProviderName.OPENAI, "authorization", "response_format"),
        (ProviderName.ANTHROPIC, "x-api-key", "output_config"),
        (ProviderName.GEMINI, "x-goog-api-key", "generationConfig"),
        (ProviderName.OLLAMA, None, "format"),
        (ProviderName.COMPATIBLE, "authorization", "response_format"),
    ],
)
def test_provider_http_contracts(
    name: ProviderName,
    auth_header: str | None,
    usage_path: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reply = '{"choice":"weekly_report"}'
    responses: dict[ProviderName, dict[str, object]] = {
        ProviderName.ANTHROPIC: {
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": reply}],
            "usage": {"input_tokens": 100, "output_tokens": 9},
        },
        ProviderName.GEMINI: {
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": reply}]}}],
            "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 9},
        },
        ProviderName.OLLAMA: {
            "done": True,
            "done_reason": "stop",
            "message": {"content": reply},
            "prompt_eval_count": 100,
            "eval_count": 9,
        },
    }
    default = {
        "choices": [{"finish_reason": "stop", "message": {"content": reply}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 9},
    }
    endpoint = "https://example.invalid/v1" if name == ProviderName.COMPATIBLE else None
    expected_url = resolve_endpoint(name, "test", endpoint)

    def responder(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == expected_url
        if auth_header:
            assert "stub-only" in request.headers[auth_header]
        else:
            assert "authorization" not in request.headers
        body = json.loads(request.content)
        assert "tools" not in body and usage_path in body
        assert "weekly_report" in json.dumps(body[usage_path])
        prompt = (
            body["contents"][0]["parts"][0]["text"]
            if name == ProviderName.GEMINI
            else body["messages"][-1]["content"]
        )
        assert "حلل المبيعات" in prompt and json.loads(prompt)["goal"] == "حلل المبيعات"
        return httpx.Response(200, json=responses.get(name, default))

    original = httpx.AsyncClient

    def mock_client(*, trust_env: bool, follow_redirects: bool) -> httpx.AsyncClient:
        assert not trust_env and not follow_redirects
        return original(transport=httpx.MockTransport(responder))

    monkeypatch.setattr(httpx, "AsyncClient", mock_client)
    provider = RestProvider(name, "test", endpoint, 1, "stub-only")
    data = asyncio.run(
        provider.complete(
            StructuredRequest(
                "Classify",
                {"goal": "حلل المبيعات"},
                ("weekly_report",),
                96,
            )
        )
    )
    assert data == ModelReply(reply, 100, 9, Decimal(0), False)


def test_tool_calls_from_provider_are_refused() -> None:
    data = {"choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [{"id": "a"}]}}]}
    adapter = RestProvider(ProviderName.OPENAI, "test", None, 1, "stub")
    with pytest.raises(ModelFailure, match="invalid_provider_response"):
        adapter._response(json.dumps(data).encode())


def test_model_transport_rejects_compressed_response(monkeypatch: pytest.MonkeyPatch) -> None:
    original = httpx.AsyncClient

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, headers={"content-encoding": "gzip"}, content=compress(b"{}"))

    def mock_client(**kwargs: object) -> httpx.AsyncClient:
        assert kwargs == {"trust_env": False, "follow_redirects": False}
        return original(transport=httpx.MockTransport(respond))

    monkeypatch.setattr(httpx, "AsyncClient", mock_client)
    provider = RestProvider(ProviderName.OLLAMA, "test", None, 1)
    with pytest.raises(ModelFailure, match="provider_response_encoding"):
        asyncio.run(provider.complete(StructuredRequest("Classify", {}, ("weekly_report",), 96)))
