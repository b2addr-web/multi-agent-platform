"""Local routing from explicit bilingual requests to approved operations."""

import re
import unicodedata
from enum import StrEnum


class Intent(StrEnum):
    SALES = "sales"
    FINANCE = "finance"
    MARKETING = "marketing"
    REPORT = "weekly_report"
    REVIEW = "review"
    UNSUPPORTED = "unsupported"


_PHRASES = {
    Intent.SALES: (
        "sales only",
        "analyze sales only",
        "analyze sales",
        "sales analysis",
        "حلل المبيعات",
        "حلل المبيعات فقط",
        "تحليل المبيعات",
        "تحليل المبيعات فقط",
    ),
    Intent.FINANCE: (
        "analyze finances",
        "analyze financial performance",
        "financial analysis",
        "حلل الوضع المالي",
        "تحليل الوضع المالي",
        "حلل الأداء المالي",
        "تحليل المالية",
    ),
    Intent.MARKETING: (
        "analyze marketing performance",
        "analyze marketing",
        "marketing analysis",
        "حلل الأداء التسويقي",
        "تحليل الأداء التسويقي",
        "حلل التسويق",
        "تحليل التسويق",
    ),
    Intent.REPORT: (
        "weekly report",
        "generate a weekly report",
        "generate a comprehensive report",
        "prepare a comprehensive business report",
        "comprehensive report",
        "analyze company performance and generate a comprehensive weekly business report",
        "أعد تقريرا شاملا",
        "إعداد تقرير شامل",
        "أعد تقرير الأعمال الأسبوعي",
        "تقرير شامل",
    ),
    Intent.REVIEW: (
        "review the previous report",
        "review a previous report",
        "review report",
        "راجع التقرير السابق",
        "مراجعة تقرير سابق",
        "مراجعة التقرير السابق",
    ),
}

_ROUTES = {phrase: route for route, phrases in _PHRASES.items() for phrase in phrases}
_MARKS = re.compile(r"[\u0640\u064b-\u0652]")


def classify_request(request: str) -> Intent:
    if not 1 <= len(request) <= 300:
        return Intent.UNSUPPORTED
    text = _MARKS.sub("", unicodedata.normalize("NFKC", request).casefold())
    text = " ".join(text.split()).rstrip(".!?؟").rstrip()
    for prefix in ("please ", "من فضلك "):
        text = text.removeprefix(prefix)
    return _ROUTES.get(text, Intent.UNSUPPORTED)
