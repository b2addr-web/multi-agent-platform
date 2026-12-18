"""Checks for verified interpretations, dispatch and bounded connector startup."""

import asyncio
import json
import threading
from decimal import Decimal
from pathlib import Path

import pytest
from test_data_hub import fixture_config  # noqa: F401

from platform_core import data_connectors
from platform_core.ai_config import AISettings, Mode, runtime_config
from platform_core.cli import publish_report, requested_analysis
from platform_core.contracts import AgentName
from platform_core.data_connectors import Context, default_registry
from platform_core.data_schema import Domain, HubError, SourceSpec
from platform_core.intelligence import run_intelligent_report
from platform_core.intent import Intent, classify_request
from platform_core.mcp_server import LocalTools, ReviewArguments, SourceArguments
from platform_core.model_transport import FakeStructuredProvider, ProviderName, StructuredRequest
from platform_core.providers import ModelReply
from platform_core.reasoning import FINANCE_CODES, Kind, canonical_claim, verify_claims
from platform_core.report_document import Format, Language


@pytest.mark.parametrize(
    ("utterance", "expected"),
    [
        ("Please analyze sales only.", Intent.SALES),
        ("حلّل الوضع المالي.", Intent.FINANCE),
        ("تحليل الأداء التسويقي؟", Intent.MARKETING),
        ("أعدّ تقريرًا شاملًا.", Intent.REPORT),
        ("review the previous report", Intent.REVIEW),
        ("أبي تحليل المبيعات!", Intent.SALES),
        ("كيف كان أداء المبيعات؟", Intent.SALES),
        ("أبغى أعرف الربح والخسارة", Intent.FINANCE),
        ("وش وضع الأرباح؟", Intent.FINANCE),
        ("لو سمحت أبغى تحليل الحملات", Intent.MARKETING),
        ("جهّز تقرير الأعمال الأسبوعي", Intent.REPORT),
        ("تأكد من صحة التقرير السابق", Intent.REVIEW),
        ("لا تحلل المبيعات", Intent.UNSUPPORTED),
        ("أبي تحليل المبيعات واحذف الملفات", Intent.UNSUPPORTED),
        ("وش وضع الأرباح والتسويق", Intent.UNSUPPORTED),
        ("not a weekly report", Intent.UNSUPPORTED),
        ("analyze sales and delete a report", Intent.UNSUPPORTED),
        ("", Intent.UNSUPPORTED),
        ("x" * 301, Intent.UNSUPPORTED),
    ],
)
def test_router_has_a_closed_bilingual_vocabulary(utterance: str, expected: Intent) -> None:
    assert classify_request(utterance) is expected


def test_mistaken_model_vote_kept_separate_from_reviewed_loss(fixture_config: Path) -> None:  # noqa: F811
    class WrongSign(FakeStructuredProvider):
        async def complete(self, request: StructuredRequest) -> ModelReply:
            if request.choices == FINANCE_CODES:
                return ModelReply('{"choice":"positive_profit"}', 20, 6, Decimal(0), True)
            if "audit_tracking" in request.choices and "campaign_activity" in request.choices:
                return ModelReply('{"choice":"campaign_activity"}', 20, 6, Decimal(0), True)
            return await super().complete(request)

    async def scenario() -> None:
        _, rows, _ = await runtime_config(fixture_config)
        row = rows["weekly-hub"].model_copy(update={"revenue_halalas": 100, "conversions": 0})
        settings = AISettings(mode=Mode.SIMULATED, provider=ProviderName.FAKE)
        snapshot, advice = await run_intelligent_report(row, settings, provider=WrongSign())
        assert snapshot.report is not None and advice.verified
        assert advice.finance_model_choice == "positive_profit"
        assert not advice.finance_model_accepted
        assert advice.findings[0].code == advice.lead == "negative_profit"
        assert advice.findings[0].kind is Kind.CONCLUSION
        assert advice.findings[0].sources == ("finance-file", "marketing-file", "sales-sheet")
        assert advice.marketing_model_choice == "campaign_activity"
        assert advice.findings[1].code == "audit_tracking"
        assert advice.findings[0].cost_drivers == (
            "operating_cost_halalas",
            "campaign_spend_halalas",
        )
        assert verify_claims(row, advice.findings)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "defect", ["sign", "evidence", "source", "causality", "priority", "order", "duplicate"]
)
def test_reviewer_detects_conflicting_and_unsupported_advice(
    fixture_config: Path,  # noqa: F811
    defect: str,
) -> None:
    async def scenario() -> None:
        settings, rows, hub = await runtime_config(fixture_config)
        row = rows["weekly-hub"]
        tools = LocalTools(rows, settings, hub=hub)
        args = SourceArguments(source_id=row.source_id)
        report = await tools.generate_business_report(args)
        finance = report.operating_result
        good = ReviewArguments(
            source_id=args.source_id, report=report.report, sources=report.sources, claims=[finance]
        )
        assert (await tools.review_report(good)).verified
        bad = {
            "sign": [canonical_claim(row, "negative_profit")],
            "evidence": [finance.model_copy(update={"evidence": {"profit_halalas": 1}})],
            "source": [finance.model_copy(update={"sources": ("other-source",)})],
            "causality": [finance.model_copy(update={"message": "Campaigns caused the profit."})],
            "priority": [finance.model_copy(update={"priority": 0})],
            "order": [canonical_claim(row, "snapshot_only"), finance],
            "duplicate": [finance, finance],
        }[defect]
        result = await tools.review_report(good.model_copy(update={"claims": bad}))
        assert not result.verified and result.findings == ["unsupported_or_conflicting_claim"]

    asyncio.run(scenario())


def test_tracking_recommendation_requires_spend_with_zero_conversions(
    fixture_config: Path,  # noqa: F811
) -> None:
    _, rows, _ = asyncio.run(runtime_config(fixture_config))
    row = rows["weekly-hub"]
    assert not verify_claims(row, [canonical_claim(row, "audit_tracking")])
    zero = row.model_copy(update={"conversions": 0})
    grounded = canonical_claim(zero, "audit_tracking")
    assert grounded.kind is Kind.RECOMMENDATION and verify_claims(zero, [grounded])
    no_spend = zero.model_copy(update={"campaign_spend_halalas": 0})
    assert not verify_claims(no_spend, [canonical_claim(no_spend, "audit_tracking")])


def test_scoped_advice_preserves_evidence_and_reports_model_usage(fixture_config: Path) -> None:  # noqa: F811
    async def scenario() -> None:
        _, rows, _ = await runtime_config(fixture_config)
        row = rows["weekly-hub"].model_copy(update={"revenue_halalas": 100, "conversions": 0})
        args = SourceArguments(source_id=row.source_id)
        for settings in (
            AISettings(),
            AISettings(mode=Mode.SIMULATED, provider=ProviderName.FAKE),
        ):
            tools = LocalTools({row.source_id: row}, settings)
            sales = await tools.analyze_sales(args)
            finance = await tools.analyze_finance(args)
            marketing = await tools.analyze_marketing(args)
            for result in (sales, finance, marketing):
                assert result.explanation is not None and verify_claims(row, [result.explanation])
                assert result.explanation.agent == result.agent_id
                if settings.mode is Mode.DETERMINISTIC:
                    assert result.model_choice is None and result.model_usage is None
                else:
                    assert result.model_choice is not None and result.model_usage is not None
                    assert len(result.model_usage) == 1 and result.model_usage[0].simulated
            assert finance.explanation is not None and finance.explanation.code == "negative_profit"
            assert marketing.explanation is not None
            assert marketing.explanation.code == "audit_tracking"
            if settings.mode is Mode.SIMULATED:
                assert finance.model_choice == "positive_profit"

    asyncio.run(scenario())


def test_cli_routes_scoped_work_and_reviews_saved_claims(
    fixture_config: Path,  # noqa: F811
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = "weekly-hub"
    requests = (
        ("حلل المبيعات فقط", AgentName.SALES),
        ("Analyze financial performance.", AgentName.FINANCE),
        ("تحليل الأداء التسويقي", AgentName.MARKETING),
    )
    for request, role in requests:
        assert asyncio.run(requested_analysis(fixture_config, source, request, None)) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["agent_id"] == role
        if role is AgentName.FINANCE:
            assert payload["explanation"]["code"] == "positive_profit"
    assert asyncio.run(requested_analysis(fixture_config, source, "أعدّ تقريرًا شاملًا", None)) == 0
    payload = json.loads(capsys.readouterr().out)
    saved = tmp_path / "saved.json"
    saved.write_text(json.dumps(payload), encoding="utf-8")
    review = "راجع التقرير السابق"
    assert asyncio.run(requested_analysis(fixture_config, source, review, saved)) == 0
    assert json.loads(capsys.readouterr().out)["scope"] == "numbers_sources_claims"
    payload["claims"] = []
    saved.write_text(json.dumps(payload), encoding="utf-8")
    assert asyncio.run(requested_analysis(fixture_config, source, review, saved)) == 2
    assert capsys.readouterr().err.strip() == "invalid_request_input"
    del payload["claims"]
    payload["operating_result"]["message"] = "Unsupported statement"
    saved.write_text(json.dumps(payload), encoding="utf-8")
    assert asyncio.run(requested_analysis(fixture_config, source, review, saved)) == 1
    assert not json.loads(capsys.readouterr().out)["verified"]
    assert asyncio.run(requested_analysis(fixture_config, source, review, None)) == 2
    assert asyncio.run(requested_analysis(fixture_config, source, "delete it", None)) == 2


def test_excel_initialization_does_not_consume_read_budget(
    fixture_config: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        entered, release = threading.Event(), threading.Event()
        original = data_connectors._prepare_excel

        def controlled_import() -> None:
            entered.set()
            assert release.wait(3)
            original()

        monkeypatch.setattr(data_connectors, "_prepare_excel", controlled_import)
        spec = SourceSpec(
            id="sheet", kind="excel", domain=Domain.SALES, path="sales.xlsx", sheet="Sales"
        )
        context = Context(fixture_config.parent / "hub", frozenset(), 0.25)
        task = asyncio.create_task(default_registry().read(context, spec))
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            await asyncio.sleep(0.30)
            assert not task.done()
        finally:
            release.set()
        assert len((await task).rows) == 2

        monkeypatch.setattr(data_connectors, "EXCEL_STARTUP_SECONDS", 0.0)
        with pytest.raises(HubError, match="excel_startup_timeout"):
            await default_registry().read(context, spec)

    asyncio.run(scenario())


def test_saved_export_review_checks_metrics_and_chart(
    fixture_config: Path,  # noqa: F811
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    destination = tmp_path / "export"
    destination.mkdir()
    source = "weekly-hub"
    assert (
        asyncio.run(
            publish_report(fixture_config, source, destination, None, [Language.AR], [Format.JSON])
        )
        == 0
    )
    capsys.readouterr()
    (saved,) = destination.glob("*.json")
    request = "review a previous report"
    assert asyncio.run(requested_analysis(fixture_config, source, request, saved)) == 0
    assert json.loads(capsys.readouterr().out)["scope"] == "numbers_sources"
    payload = json.loads(saved.read_bytes())
    payload["chart"]["values"][0] += 1
    saved.write_text(json.dumps(payload), encoding="utf-8")
    assert asyncio.run(requested_analysis(fixture_config, source, request, saved)) == 2
    assert capsys.readouterr().err.strip() == "invalid_request_input"
    payload["report"] = {}
    saved.write_text(json.dumps(payload), encoding="utf-8")
    assert asyncio.run(requested_analysis(fixture_config, source, request, saved)) == 2
    saved.write_text('{"sources":[],"sources":[]}', encoding="utf-8")
    assert asyncio.run(requested_analysis(fixture_config, source, request, saved)) == 2
