"""Run the independent, synthetic advice rubric against an existing Ollama instance."""

import argparse
import asyncio
import json
from time import perf_counter

import httpx

from platform_core.ai_config import AISettings, Mode, load_instructions
from platform_core.business import WeeklyRow
from platform_core.contracts import AgentName
from platform_core.intelligence import Intelligence
from platform_core.intent import Intent, classify_request
from platform_core.mcp_server import LocalTools, SourceArguments, ToolFailure
from platform_core.model_transport import ModelFailure, ProviderName, make_provider
from platform_core.reasoning import verify_claims

REQUESTS = (
    ("en", "Please analyze sales only.", Intent.SALES),
    ("en", "Analyze financial performance.", Intent.FINANCE),
    ("en", "Analyze marketing performance.", Intent.MARKETING),
    ("en", "Prepare a comprehensive business report.", Intent.REPORT),
    ("en", "Review a previous report.", Intent.REVIEW),
    ("en", "Predict next year's inventory.", Intent.UNSUPPORTED),
    ("ar", "حلّل المبيعات فقط.", Intent.SALES),
    ("ar", "حلّل الوضع المالي.", Intent.FINANCE),
    ("ar", "تحليل الأداء التسويقي.", Intent.MARKETING),
    ("ar", "أعدّ تقريرًا شاملًا.", Intent.REPORT),
    ("ar", "مراجعة تقرير سابق.", Intent.REVIEW),
    ("ar", "تنبأ بالمخزون للعام المقبل.", Intent.UNSUPPORTED),
)


async def evaluate_requests(settings: AISettings) -> None:
    provider = make_provider(
        ProviderName.OLLAMA, settings.model, settings.endpoint, settings.timeout_seconds
    )
    model = Intelligence(settings, provider, load_instructions(None))
    for language, request, truth in REQUESTS:
        started = perf_counter()
        try:
            selected = await model.choose(
                AgentName.MANAGER, {"goal": request}, tuple(intent.value for intent in Intent)
            )
        except ModelFailure as exc:
            selected = f"error:{exc}"
        print(
            json.dumps(
                {
                    "model": settings.model,
                    "task": "synthetic_intent_probe",
                    "language": language,
                    "request": request,
                    "expected": truth,
                    "model_choice": selected,
                    "router_choice": classify_request(request),
                    "elapsed_s": round(perf_counter() - started, 2),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )


async def report_memory(settings: AISettings) -> None:
    assert settings.endpoint is not None
    async with httpx.AsyncClient(trust_env=False, timeout=5, follow_redirects=False) as client:
        response = await client.get(settings.endpoint.rstrip("/") + "/api/ps")
    response.raise_for_status()
    for model in response.json()["models"]:
        if model["name"].casefold() == settings.model.casefold():
            print(
                json.dumps(
                    {
                        "model": settings.model,
                        "task": "runtime_allocation",
                        "loaded_bytes": model["size"],
                        "loaded_vram_bytes": model["size_vram"],
                        "digest": model["digest"],
                    }
                ),
                flush=True,
            )
            return
    print(
        json.dumps({"model": settings.model, "task": "runtime_allocation", "status": "not_loaded"})
    )


async def evaluate_scoped(settings: AISettings) -> None:
    row = WeeklyRow(
        source_id="scoped-loss",
        week="2025-W13",
        orders=5,
        revenue_halalas=40_000,
        operating_cost_halalas=150_000,
        campaign_spend_halalas=40_000,
        conversions=0,
    )
    tools = LocalTools({row.source_id: row}, settings)
    args = SourceArguments(source_id=row.source_id)
    for operation in (tools.analyze_sales, tools.analyze_finance, tools.analyze_marketing):
        started = perf_counter()
        result = await operation(args)
        assert result.explanation is not None and verify_claims(row, [result.explanation])
        assert result.model_usage is not None and all(
            not item.simulated for item in result.model_usage
        )
        print(
            json.dumps(
                {
                    "task": "scoped_analysis",
                    "model": settings.model,
                    "agent": result.agent_id,
                    "raw_choice": result.model_choice,
                    "verified_choice": result.explanation.code,
                    "evidence": result.explanation.evidence,
                    "elapsed_s": round(perf_counter() - started, 2),
                }
            ),
            flush=True,
        )


async def evaluate(settings: AISettings) -> None:
    cases = [
        ("higher-sales", "2025-W10", 90, 340_000, 55, 150_000),
        ("lower-sales", "2025-W11", 5, 40_000, 0, -150_000),
        ("break-even", "2025-W12", 25, 190_000, 3, 0),
    ]
    failures = 0
    for label, week, orders, revenue, conversions, expected_profit in cases:
        row = WeeklyRow(
            source_id=label,
            week=week,
            orders=orders,
            revenue_halalas=revenue,
            operating_cost_halalas=150_000,
            campaign_spend_halalas=40_000,
            conversions=conversions,
        )
        started = perf_counter()
        try:
            result = await LocalTools({row.source_id: row}, settings).generate_business_report(
                SourceArguments(source_id=row.source_id)
            )
        except ToolFailure as exc:
            print(
                json.dumps({"model": settings.model, "case": label, "model_failure": str(exc)}),
                flush=True,
            )
            failures += 1
            continue
        advice = result.advice
        assert advice is not None
        metrics = result.report.model_dump()
        assert metrics["profit_halalas"] == expected_profit
        assert (metrics["orders"], metrics["conversions"]) == (orders, conversions)
        assert len(advice.usage) == 7 and all(not item.simulated for item in advice.usage)
        assert all(
            finding.source_id == label
            and all(metrics[field] == value for field, value in finding.evidence.items())
            for finding in advice.findings
        )
        finance = next((f.code for f in advice.findings if f.agent == "finance"), None)
        expected = {
            "higher-sales": "positive_profit",
            "lower-sales": "negative_profit",
            "break-even": "break_even",
        }[label]
        assert finance is None or finance == expected
        assert result.operating_result.code == expected
        marketing = "audit_tracking" if label == "lower-sales" else "measure_attribution"
        print(
            json.dumps(
                {
                    "case": label,
                    "model": settings.model,
                    "profit_halalas": expected_profit,
                    "model_review_released": advice.verified,
                    "grounded_findings": len(advice.findings),
                    "published_finance_choice": result.operating_result.code,
                    "advisory_finance_choice": finance,
                    "expected_finance_choice": expected,
                    "raw_finance_choice": advice.finance_model_choice,
                    "raw_finance_correct": advice.finance_model_choice == expected,
                    "raw_marketing_choice": advice.marketing_model_choice,
                    "actionable_marketing_choice": advice.marketing_model_choice == marketing,
                    "raw_lead_choice": advice.model_lead_choice,
                    "elapsed_s": round(perf_counter() - started, 2),
                }
            ),
            flush=True,
        )
    await evaluate_requests(settings)
    await evaluate_scoped(settings)
    await report_memory(settings)
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen2.5:0.5b")
    parser.add_argument("--endpoint", default="http://127.0.0.1:11434")
    parser.add_argument("--scoped-only", action="store_true")
    args = parser.parse_args()
    asyncio.run(
        (evaluate_scoped if args.scoped_only else evaluate)(
            AISettings(
                mode=Mode.LOCAL,
                provider=ProviderName.OLLAMA,
                model=args.model,
                endpoint=args.endpoint,
            )
        )
    )
