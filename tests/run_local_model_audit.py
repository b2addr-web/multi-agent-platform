"""Run the independent, synthetic advice rubric against an existing Ollama instance."""

import argparse
import asyncio
import json
from time import perf_counter

from platform_core.ai_config import AISettings, Mode
from platform_core.business import WeeklyRow
from platform_core.intelligence import run_intelligent_report
from platform_core.model_transport import ModelFailure, ProviderName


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
            result, advice = await run_intelligent_report(row, settings)
        except ModelFailure as exc:
            print(json.dumps({"case": label, "model_failure": str(exc)}), flush=True)
            failures += 1
            continue
        assert result.report is not None
        metrics = result.report.output
        assert metrics["profit_halalas"] == expected_profit
        assert (metrics["orders"], metrics["conversions"]) == (orders, conversions)
        assert len(advice.usage) == 7 and all(not item.simulated for item in advice.usage)
        assert all(
            finding.source_id == label
            and all(metrics[field] == value for field, value in finding.evidence.items())
            for finding in advice.findings
        )
        finance = next((f.code for f in advice.findings if f.agent == "finance"), None)
        assert finance != ("nonpositive_profit" if expected_profit > 0 else "positive_profit")
        print(
            json.dumps(
                {
                    "case": label,
                    "profit_halalas": expected_profit,
                    "model_review_released": advice.verified,
                    "grounded_findings": len(advice.findings),
                    "finance_choice": finance,
                    "explicit_profit_interpretation": finance
                    in {"positive_profit", "nonpositive_profit"},
                    "requests_marketing_attribution": any(
                        finding.code == "measure_attribution" for finding in advice.findings
                    ),
                    "elapsed_s": round(perf_counter() - started, 2),
                }
            ),
            flush=True,
        )
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen2.5:0.5b")
    parser.add_argument("--endpoint", default="http://127.0.0.1:11434")
    args = parser.parse_args()
    asyncio.run(
        evaluate(
            AISettings(
                mode=Mode.LOCAL,
                provider=ProviderName.OLLAMA,
                model=args.model,
                endpoint=args.endpoint,
            )
        )
    )
