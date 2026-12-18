"""Build and independently verify claims from the approved weekly source."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from .business import WeeklyRow
from .contracts import AgentName


class Kind(StrEnum):
    OBSERVATION = "observation"
    CONCLUSION = "conclusion"
    RECOMMENDATION = "recommendation"


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: AgentName
    code: str
    kind: Kind
    priority: int
    message: str
    message_ar: str
    source_id: str
    sources: tuple[str, ...]
    evidence: dict[str, int]
    cost_drivers: tuple[str, ...] = ()


@dataclass(frozen=True)
class Claim:
    agent: AgentName
    kind: Kind
    priority: int
    message: str
    message_ar: str
    fields: tuple[str, ...]


FINANCE_CODES = ("positive_profit", "negative_profit", "break_even")
COST_FIELDS = ("operating_cost_halalas", "campaign_spend_halalas")
FINANCE_FIELDS = ("profit_halalas", "revenue_halalas", *COST_FIELDS)
MARKETING_FIELDS = ("campaign_spend_halalas", "conversions")

_CLAIMS = {
    "positive_profit": Claim(
        AgentName.FINANCE,
        Kind.CONCLUSION,
        90,
        "Revenue exceeded combined operating and campaign costs for the recorded week.",
        "تجاوزت الإيرادات مجموع تكاليف التشغيل والحملات في الأسبوع المسجّل.",
        FINANCE_FIELDS,
    ),
    "negative_profit": Claim(
        AgentName.FINANCE,
        Kind.CONCLUSION,
        100,
        "Combined operating and campaign costs exceeded recorded revenue.",
        "تجاوز مجموع تكاليف التشغيل والحملات الإيرادات المسجّلة.",
        FINANCE_FIELDS,
    ),
    "break_even": Claim(
        AgentName.FINANCE,
        Kind.CONCLUSION,
        95,
        "Recorded revenue exactly covered combined operating and campaign costs.",
        "غطّت الإيرادات المسجّلة مجموع تكاليف التشغيل والحملات بالضبط.",
        FINANCE_FIELDS,
    ),
    "snapshot_only": Claim(
        AgentName.DATA,
        Kind.OBSERVATION,
        45,
        "The evidence covers one week. Trend and causal effects cannot be determined.",
        "تغطي الأدلة أسبوعًا واحدًا. اتجاه التغير وأثر العوامل السببية غير معلومين.",
        ("orders",),
    ),
    "reconcile_source": Claim(
        AgentName.DATA,
        Kind.RECOMMENDATION,
        55,
        "Reconcile the order count against the upstream source before reusing it.",
        "طابق عدد الطلبات مع نظام المصدر قبل إعادة استخدامه.",
        ("orders",),
    ),
    "order_volume": Claim(
        AgentName.SALES,
        Kind.OBSERVATION,
        35,
        "The evidence records the order count for the selected week.",
        "توثّق الأدلة عدد الطلبات للأسبوع المحدد.",
        ("orders",),
    ),
    "recorded_revenue": Claim(
        AgentName.SALES,
        Kind.OBSERVATION,
        35,
        "The evidence records sales revenue for the selected week.",
        "توثّق الأدلة إيرادات المبيعات للأسبوع المحدد.",
        ("revenue_halalas",),
    ),
    "campaign_activity": Claim(
        AgentName.MARKETING,
        Kind.OBSERVATION,
        40,
        "The snapshot lists spend and conversions. Incremental return remains unknown.",
        "تعرض اللقطة الإنفاق والتحويلات. العائد الإضافي غير معلوم.",
        MARKETING_FIELDS,
    ),
    "measure_attribution": Claim(
        AgentName.MARKETING,
        Kind.RECOMMENDATION,
        65,
        "Reconcile conversion tracking and attribution before changing campaign spend.",
        "طابق تتبع التحويلات وإسنادها قبل تغيير إنفاق الحملات.",
        MARKETING_FIELDS,
    ),
    "audit_tracking": Claim(
        AgentName.MARKETING,
        Kind.RECOMMENDATION,
        80,
        "Spend was recorded with zero conversions. Check tracking before judging performance.",
        "سُجّل إنفاق مع صفر تحويلات. تحقّق من التتبع قبل الحكم على الأداء.",
        MARKETING_FIELDS,
    ),
}


def facts(row: WeeklyRow) -> dict[str, int]:
    return {
        "orders": row.orders,
        "conversions": row.conversions,
        "revenue_halalas": row.revenue_halalas,
        "operating_cost_halalas": row.operating_cost_halalas,
        "campaign_spend_halalas": row.campaign_spend_halalas,
        "profit_halalas": row.revenue_halalas
        - row.operating_cost_halalas
        - row.campaign_spend_halalas,
    }


def finance_code(net: int) -> str:
    if net > 0:
        return "positive_profit"
    return "negative_profit" if net < 0 else "break_even"


def finance_explanation(net: int, *, arabic: bool) -> str:
    template = _CLAIMS[finance_code(net)]
    return template.message_ar if arabic else template.message


def options(row: WeeklyRow) -> dict[AgentName, tuple[str, ...]]:
    marketing: tuple[str, ...] = ("measure_attribution", "campaign_activity")
    if row.campaign_spend_halalas > 0 and row.conversions == 0:
        marketing = ("audit_tracking", *marketing)
    return {
        AgentName.DATA: ("snapshot_only", "reconcile_source"),
        AgentName.SALES: ("order_volume", "recorded_revenue"),
        AgentName.FINANCE: FINANCE_CODES,
        AgentName.MARKETING: marketing,
    }


def decision_context(row: WeeklyRow, choices: tuple[str, ...]) -> dict[str, object]:
    values = facts(row)
    fields = dict.fromkeys(field for code in choices for field in _CLAIMS[code].fields)
    return {"evidence": {field: values[field] for field in fields}}


def preferred_claim(row: WeeklyRow, role: AgentName, selected: str | None = None) -> Finding:
    choices = options(row)[role]
    if role is AgentName.FINANCE:
        code = finance_code(facts(row)["profit_halalas"])
    elif role is AgentName.MARKETING and "audit_tracking" in choices:
        code = "audit_tracking"
    else:
        code = selected if selected is not None and selected in choices else choices[0]
    return canonical_claim(row, code)


def canonical_claim(row: WeeklyRow, code: str) -> Finding:
    template = _CLAIMS[code]
    values = facts(row)
    # Keep physical citations when the authorized hub supplied per-metric lineage.
    if row.lineage:
        sources = tuple(
            sorted({source for field in template.fields for source in row.lineage.get(field, ())})
        )
    else:
        sources = (row.source_id,)
    drivers = (
        tuple(sorted(COST_FIELDS, key=lambda field: -abs(values[field])))
        if template.agent is AgentName.FINANCE
        else ()
    )
    return Finding(
        agent=template.agent,
        code=code,
        kind=template.kind,
        priority=template.priority,
        source_id=row.source_id,
        sources=sources,
        evidence={f: values[f] for f in template.fields},
        message=template.message,
        message_ar=template.message_ar,
        cost_drivers=drivers,
    )


def verify_claims(row: WeeklyRow, claims: Sequence[Finding]) -> bool:
    """Check semantics and citations independently of the model's approval."""
    expected_finance = finance_code(facts(row)["profit_halalas"])
    allowed = options(row)
    seen: set[AgentName] = set()
    priority = float("inf")
    for claim in claims:
        if (
            claim.agent in seen
            or claim.priority > priority
            or claim.code not in allowed.get(claim.agent, ())
            or (claim.agent is AgentName.FINANCE and claim.code != expected_finance)
            or not claim.sources
            or claim != canonical_claim(row, claim.code)
        ):
            return False
        seen.add(claim.agent)
        priority = claim.priority
    return True
