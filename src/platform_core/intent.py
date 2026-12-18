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
        "ابي تحليل المبيعات",
        "ابغى تحليل المبيعات",
        "كيف كان اداء المبيعات",
        "وش وضع المبيعات",
        "حلل أداء المبيعات",
        "اعطني تحليل المبيعات",
        "how did sales perform",
    ),
    Intent.FINANCE: (
        "analyze finances",
        "analyze financial performance",
        "financial analysis",
        "حلل الوضع المالي",
        "تحليل الوضع المالي",
        "حلل الأداء المالي",
        "تحليل المالية",
        "ابي تحليل الارباح والخسائر",
        "ابغى اعرف الربح والخسارة",
        "هل حققنا ربحا ام خسارة",
        "وش وضع الارباح",
        "حلل الارباح والخسائر",
        "تحليل الارباح والخسائر",
        "analyze profit and loss",
    ),
    Intent.MARKETING: (
        "analyze marketing performance",
        "analyze marketing",
        "marketing analysis",
        "حلل الأداء التسويقي",
        "تحليل الأداء التسويقي",
        "حلل التسويق",
        "تحليل التسويق",
        "ابي تحليل الحملات التسويقية",
        "ابغى تحليل الحملات",
        "كيف كان اداء الحملات",
        "وش وضع التسويق",
        "حلل الحملات التسويقية",
        "analyze campaign performance",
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
        "ابي تقرير شامل عن اداء الشركة",
        "ابغى تقرير شامل",
        "اعطني تقرير شامل",
        "جهز تقرير الاعمال الاسبوعي",
        "سوي تقرير شامل",
        "generate a comprehensive business report",
    ),
    Intent.REVIEW: (
        "review the previous report",
        "review a previous report",
        "review report",
        "راجع التقرير السابق",
        "مراجعة تقرير سابق",
        "مراجعة التقرير السابق",
        "تأكد من صحة التقرير السابق",
        "ابي مراجعة التقرير السابق",
        "دقق التقرير السابق",
        "راجع صحة التقرير",
        "verify the previous report",
    ),
}

_MARKS = re.compile(r"[\u0640\u064b-\u0652\u0670]")
_LETTERS = str.maketrans("أإآٱى", "ااااي")


def _normalize(request: str) -> str:
    text = _MARKS.sub("", unicodedata.normalize("NFKC", request).casefold())
    return " ".join(text.translate(_LETTERS).split()).rstrip(".!?؟").rstrip()


_ROUTES = {_normalize(phrase): route for route, phrases in _PHRASES.items() for phrase in phrases}


def classify_request(request: str) -> Intent:
    if not 1 <= len(request) <= 300:
        return Intent.UNSUPPORTED
    text = _normalize(request)
    for prefix in ("please ", "من فضلك ", "لو سمحت "):
        text = text.removeprefix(prefix)
    return _ROUTES.get(text, Intent.UNSUPPORTED)
