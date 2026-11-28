"""Offline renderers. No application data is interpolated into formulas or links."""

import json
import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from typing import Any

from .report_document import MONEY, Document, Format, Theme, money

FONT = Path(__file__).with_name("report_assets") / "NotoSansArabic.ttf"
CHART_HEIGHT = 3
CHART_WIDTH = 79
PDF_EVIDENCE_PER_PAGE = 28
SIGNED_NUMBER = re.compile(r"-\d[\d,]*(?:\.\d+)?")


def source_rows(doc: Document) -> list[tuple[str, str, int]]:
    names = {metric.key: metric.label for metric in doc.metrics}
    return [(names[key], source, count) for key, source, count in doc.approved.evidence]


def metric_rows(doc: Document) -> list[tuple[str, str, str]]:
    return [(metric.label, metric.display, metric.unit) for metric in doc.metrics]


def json_payload(doc: Document) -> dict[str, object]:
    return {
        "id": str(doc.approved.id),
        "language": doc.language.value,
        "direction": "rtl" if doc.rtl else "ltr",
        "title": doc.title,
        "week": doc.approved.week,
        "currency": "SAR",
        "summary": doc.summary,
        "metrics": [
            {
                "key": metric.key,
                "label": metric.label,
                "value": metric.value,
                "unit": "halalas" if metric.key in MONEY else "count",
            }
            for metric in doc.metrics
        ],
        "chart": {
            "title": doc.chart_title,
            "unit": "halalas",
            "keys": list(MONEY),
            "values": [item.value for item in doc.chart],
        },
        "analysis": [{"heading": heading, "text": text} for heading, text in doc.notes],
        "sources": list(doc.approved.sources),
        "evidence": [
            {"metric": key, "source": source, "records": count}
            for key, source, count in doc.approved.evidence
        ],
        "review": {
            "state": "approved",
            "checks": list(doc.approved.checks),
            "corrections": doc.approved.corrections,
            "text": doc.review,
        },
    }


def markdown(doc: Document) -> str:
    def table(headers: tuple[str, ...], rows: Sequence[tuple[str, ...]]) -> list[str]:
        return [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join("---" for _ in headers) + " |",
            *("| " + " | ".join(row) + " |" for row in rows),
        ]

    lines = [
        f"# {doc.title}",
        "",
        f"{doc.period}: {doc.approved.week}",
        "",
        f"## {doc.summary_title}",
        "",
        doc.summary,
        "",
        f"## {doc.metrics_title}",
        "",
        *table(doc.columns, metric_rows(doc)),
        "",
        f"## {doc.chart_title}",
        "",
    ]
    largest = max(1, max(abs(item.value) for item in doc.chart))
    lines.extend(
        f"- {item.label}: {item.display} {item.unit} "
        f"({'-' if item.value < 0 else ''}{'█' * round(20 * abs(item.value) / largest)})"
        for item in doc.chart
    )
    for heading, detail in doc.notes:
        lines.extend(["", f"## {heading}", "", detail])
    lines.extend(["", f"## {doc.evidence_title}", ""])
    lines.extend(f"- {source}" for source in doc.approved.sources)
    if doc.approved.evidence:
        lines.extend(
            [
                "",
                *table(
                    doc.evidence_columns,
                    [(label, source, str(count)) for label, source, count in source_rows(doc)],
                ),
            ]
        )
    lines.extend(["", f"## {doc.review_title}", "", doc.review, ""])
    if doc.rtl:
        # Local Markdown renderers that allow HTML honor the wrapper; Unicode stays logical.
        lines = ['<div dir="rtl" lang="ar">', "", *lines, "</div>", ""]
    return "\n".join(lines)


def _rgb(hex_color: str) -> tuple[int, int, int]:
    return (int(hex_color[:2], 16), int(hex_color[2:4], 16), int(hex_color[4:], 16))


def chart_bounds(doc: Document) -> list[tuple[float, float]]:
    largest = max(1, max(abs(item.value) for item in doc.chart))
    return [
        (CHART_WIDTH * abs(item.value) / largest, -1.0 if item.value < 0 else 1.0)
        for item in doc.chart
    ]


def pdf_export(doc: Document, theme: Theme) -> bytes:
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

    pdf = FPDF()
    pdf.set_margins(16, 15, 16)
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.set_title(doc.title)
    pdf.set_author("Multi-Agent Reporting")
    pdf.set_lang(doc.language.value)
    pdf.add_font("Noto", fname=FONT)
    pdf.set_text_shaping(True)
    align = "R" if doc.rtl else "L"

    @contextmanager
    def actual_text(value: str) -> Iterator[None]:
        # Preserve logical Unicode for assistive readers independently of shaped glyph order.
        unencoded = (b"\xfe\xff" + value.encode("utf-16-be")).hex()
        pdf._out(f"/Span << /ActualText <{unencoded}> >> BDC")
        try:
            yield
        finally:
            pdf._out("EMC")

    def text(value: str, size: int = 11, height: int = 7, *, accent: bool = False) -> None:
        pdf.set_font("Noto", size=size)
        pdf.set_text_color(*_rgb(theme.accent if accent else theme.ink))
        shown = (
            SIGNED_NUMBER.sub(lambda match: f"\u2066{match[0]}\u2069", value) if doc.rtl else value
        )
        with actual_text(value):
            pdf.multi_cell(0, height, shown, align=align, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def heading(title: str) -> None:
        pdf.ln(4)
        text(title, 15, 9, accent=True)

    def row(values: tuple[str, str, str], fill: bool = False, *, evidence: bool = False) -> None:
        widths = (65, 81, 32) if evidence else (88, 50, 40)
        pdf.set_text_color(*_rgb(theme.ink))
        pdf.set_fill_color(*_rgb(theme.pale))
        cells = list(zip(widths, values, strict=True))
        for width, value in reversed(cells) if doc.rtl else cells:
            signed = doc.rtl and SIGNED_NUMBER.fullmatch(value) is not None
            if signed:
                pdf.set_text_shaping(True, direction="ltr")
            pdf.set_font("Noto", size=11)
            needed = pdf.get_string_width(value)
            if needed > width - 3:
                pdf.set_font("Noto", size=11 * (width - 3) / needed)
            with actual_text(value):
                pdf.cell(width, 8, value, align=align, fill=fill)
            if signed:
                pdf.set_text_shaping(True)
        pdf.ln(8)

    pdf.add_page()
    text(doc.title, 27, 15, accent=True)
    text(doc.period)
    text(doc.approved.week)
    heading(doc.summary_title)
    text(doc.summary, 12, 8)
    heading(doc.metrics_title)
    row(doc.columns, True)
    for values in metric_rows(doc):
        row(values)
    heading(doc.chart_title)
    for metric, (width, sign) in zip(doc.chart, chart_bounds(doc), strict=True):
        text(f"{metric.label}  {metric.display}", 10, 6)
        pdf.set_fill_color(*_rgb(theme.accent))
        # Zero is at the horizontal center; exact widths are inspected after reopening.
        zero = 105
        if width:
            pdf.rect(zero if sign > 0 else zero - width, pdf.get_y(), width, CHART_HEIGHT, "F")
        pdf.ln(7)
    pdf.add_page()
    for title, detail in doc.notes:
        heading(title)
        text(detail)
    heading(doc.evidence_title)
    for source in doc.approved.sources:
        text(source)
    heading(doc.review_title)
    text(doc.review)
    if doc.approved.evidence:
        pdf.add_page()
        heading(doc.evidence_title)
        row(doc.evidence_columns, True, evidence=True)
        for index, (label, source, count) in enumerate(source_rows(doc)):
            if index and index % PDF_EVIDENCE_PER_PAGE == 0:
                pdf.add_page()
                row(doc.evidence_columns, True, evidence=True)
            row((label, source, str(count)), evidence=True)
    return bytes(pdf.output())


def excel_values(doc: Document) -> tuple[list[list[object]], list[list[object]]]:
    overview: list[list[object]] = [
        [doc.title],
        [doc.period, doc.approved.week],
        [doc.summary],
        list(doc.columns),
    ]
    for metric in doc.metrics:
        value = float(money(metric.value)) if metric.key in MONEY else metric.value
        overview.append([metric.label, value, metric.unit])
    for heading, detail in doc.notes:
        overview.append([heading, detail])
    evidence: list[list[object]] = [[doc.evidence_title]]
    evidence.extend([source] for source in doc.approved.sources)
    evidence.extend(([doc.review_title, doc.review], list(doc.evidence_columns)))
    evidence.extend(list(item) for item in source_rows(doc))
    return overview, evidence


def excel_export(doc: Document, theme: Theme) -> bytes:
    from openpyxl import Workbook  # type: ignore[import-untyped]
    from openpyxl.chart import BarChart, Reference  # type: ignore[import-untyped]
    from openpyxl.chart.data_source import (  # type: ignore[import-untyped]
        AxDataSource,
        NumData,
        NumVal,
        StrData,
        StrRef,
        StrVal,
    )
    from openpyxl.drawing.text import ParagraphProperties  # type: ignore[import-untyped]
    from openpyxl.styles import Alignment, Font, PatternFill  # type: ignore[import-untyped]

    workbook = Workbook()
    workbook.properties.creator = "Multi-Agent Reporting"
    workbook.properties.lastModifiedBy = "Multi-Agent Reporting"
    overview = workbook.active
    overview.title = "Overview"
    sheets = (overview, workbook.create_sheet("Evidence"))
    for sheet, records in zip(sheets, excel_values(doc), strict=True):
        sheet.sheet_view.rightToLeft = doc.rtl
        sheet.sheet_view.showGridLines = False
        sheet.freeze_panes = "A5" if sheet is overview else "A2"
        for column, width in zip("ABC", (33, 59, 12), strict=True):
            sheet.column_dimensions[column].width = width
        for index, values in enumerate(records, 1):
            sheet.append(values)
            for cell in sheet[index]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                cell.alignment = Alignment(
                    horizontal="right" if doc.rtl else "left",
                    vertical="center",
                    readingOrder=2 if doc.rtl and cell.value != doc.approved.week else 1,
                    wrap_text=True,
                )
                cell.font = Font(name="Arial", size=11, color=theme.ink)
                cell.fill = PatternFill("solid", fgColor=theme.pale if index % 2 == 0 else "FFFFFF")
            sheet.row_dimensions[index].height = 24
        sheet.row_dimensions[1].height = 36
        sheet["A1"].font = Font(name="Arial", size=21, bold=True, color=theme.accent)
        sheet.merge_cells("A1:C1")
    overview.merge_cells("A3:C3")
    overview.row_dimensions[3].height = 35
    for index in range(6, 10):
        overview.cell(index, 2).number_format = "#,##0.00;[Red](#,##0.00)"
    for index in range(11, 16):
        overview.merge_cells(start_row=index, start_column=2, end_row=index, end_column=3)
        overview.row_dimensions[index].height = 35
    chart = BarChart()
    chart.type = "bar"
    chart.title = doc.chart_title
    for paragraph in chart.title.tx.rich.p:
        paragraph.pPr = ParagraphProperties(rtl=doc.rtl)
    chart.width = 18
    chart.height = 10
    chart.legend = None
    chart.add_data(Reference(overview, min_col=2, min_row=6, max_row=9))
    chart.series[0].cat = AxDataSource(
        strRef=StrRef(
            f=str(Reference(overview, min_col=1, min_row=6, max_row=9)),
            strCache=StrData(
                ptCount=4, pt=[StrVal(idx=i, v=item.label) for i, item in enumerate(doc.chart)]
            ),
        )
    )
    chart.series[0].val.numRef.numCache = NumData(
        ptCount=4,
        pt=[NumVal(idx=i, v=float(money(item.value))) for i, item in enumerate(doc.chart)],
    )
    chart.series[0].graphicalProperties.solidFill = theme.accent
    overview.add_chart(chart, "E4")
    stream = BytesIO()
    workbook.save(stream)
    workbook.close()
    return stream.getvalue()


def deck_text(doc: Document) -> list[list[str]]:
    first = [doc.title, doc.period, doc.approved.week, doc.summary_title, doc.summary]
    detail = [value for pair in doc.notes for value in pair]
    return [
        first,
        [doc.metrics_title],
        [doc.chart_title],
        detail,
        [doc.evidence_title, *doc.approved.sources, doc.review_title, doc.review],
    ]


def ppt_export(doc: Document, theme: Theme) -> bytes:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.enum.text import PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Inches, Pt

    ppt = Presentation()
    ppt.slide_width = Inches(13.333)
    ppt.slide_height = Inches(7.5)
    ppt.core_properties.author = "Multi-Agent Reporting"
    ppt.core_properties.last_modified_by = "Multi-Agent Reporting"
    ppt.core_properties.title = doc.title

    def paragraph(p: Any, value: str, size: int, color: str) -> None:
        p.text = value
        p.alignment = PP_ALIGN.RIGHT if doc.rtl else PP_ALIGN.LEFT
        rtl_text = doc.rtl and value != doc.approved.week
        p._p.get_or_add_pPr().set("rtl", "1" if rtl_text else "0")
        for run in p.runs:
            run.font.name = "Arial"
            run.font.size = Pt(size)
            run.font.color.rgb = RGBColor(*_rgb(color))  # type: ignore[no-untyped-call]
            rpr = run._r.get_or_add_rPr()
            rpr.set("lang", "ar-SA" if rtl_text else "en-US")
            if rtl_text:
                script_font = OxmlElement("a:cs")
                script_font.set("typeface", "Arial")
                rpr.append(script_font)

    def box(
        slide: Any,
        value: str,
        y: float,
        size: int,
        *,
        tall: float = 0.58,
        x: float = 0.85,
        width: float = 11.6,
        accent: bool = False,
    ) -> None:
        shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(width), Inches(tall))
        frame = shape.text_frame
        frame.word_wrap = True
        frame.margin_left = frame.margin_right = Inches(0)
        frame.margin_top = frame.margin_bottom = Inches(0)
        paragraph(frame.paragraphs[0], value, size, theme.accent if accent else theme.ink)

    for idx, texts in enumerate(deck_text(doc)):
        slide = ppt.slides.add_slide(ppt.slide_layouts[6])
        if idx == 0:
            box(slide, texts[0], 1.55, 43, tall=1.1, accent=True)
            box(slide, texts[1], 2.85, 17)
            box(slide, texts[2], 3.22, 17)
            box(slide, texts[3], 3.95, 23, accent=True)
            box(slide, texts[4], 4.55, 22, tall=1.1)
        elif idx == 1:
            box(slide, texts[0], 0.55, 33, accent=True)
            shape = slide.shapes.add_table(
                7, 3, Inches(0.85), Inches(1.55), Inches(11.6), Inches(5.05)
            )
            table = shape.table
            table._tbl.tblPr.set("rtl", "1" if doc.rtl else "0")
            for index, width in enumerate((5.8, 3.5, 2.3)):
                table.columns[index].width = Inches(width)
            for i, values in enumerate([doc.columns, *metric_rows(doc)]):
                for j, value in enumerate(values):
                    cell = table.cell(i, j)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor(  # type: ignore[no-untyped-call]
                        *_rgb(theme.pale if i % 2 == 0 else "FFFFFF")
                    )
                    paragraph(cell.text_frame.paragraphs[0], value, 19, theme.ink)
        elif idx == 2:
            box(slide, texts[0], 0.55, 33, accent=True)
            data = CategoryChartData()  # type: ignore[no-untyped-call]
            data.categories = [item.label for item in doc.chart]
            data.add_series(  # type: ignore[no-untyped-call]
                "SAR", [float(money(item.value)) for item in doc.chart]
            )
            frame = slide.shapes.add_chart(
                XL_CHART_TYPE.BAR_CLUSTERED,
                Inches(0.85),
                Inches(1.48),
                Inches(11.6),
                Inches(5.25),
                data,
            )
            chart = frame.chart
            # CategoryChartData writes signed axis IDs. OOXML requires unsigned IDs.
            axis_ids: dict[str, str] = {}
            for node in chart._chartSpace.iter(qn("c:axId"), qn("c:crossAx")):
                original = node.attrib["val"]
                node.set("val", axis_ids.setdefault(original, str(100 + len(axis_ids))))
            chart.has_legend = False
            chart.series[0].format.fill.solid()
            chart.series[0].format.fill.fore_color.rgb = RGBColor(  # type: ignore[no-untyped-call]
                *_rgb(theme.accent)
            )
            chart.category_axis.tick_labels.font.name = "Arial"
            chart.category_axis.tick_labels.font.size = Pt(18)
            chart.value_axis.tick_labels.number_format = "#,##0"
            chart.plots[0].has_data_labels = True
            chart.plots[0].data_labels.number_format = "#,##0.00"
        elif idx == 3:
            for offset, pair in enumerate(doc.notes):
                box(slide, pair[0], 0.46 + 1.32 * offset, 23, accent=True)
                box(slide, pair[1], 0.96 + 1.32 * offset, 17, tall=0.77)
        else:
            box(slide, texts[0], 0.55, 33, accent=True)
            for index, source in enumerate(doc.approved.sources):
                column = index // 6
                if doc.rtl:
                    column = 1 - column
                box(slide, source, 1.52 + 0.46 * (index % 6), 16, x=0.85 + 5.8 * column, width=5.55)
            box(slide, doc.review_title, 5.0, 24, accent=True)
            box(slide, doc.review, 5.65, 20, tall=0.9)
    stream = BytesIO()
    ppt.save(stream)
    return stream.getvalue()


def render(doc: Document, fmt: Format, theme: Theme) -> bytes:
    if fmt is Format.JSON:
        return (json.dumps(json_payload(doc), ensure_ascii=False, indent=2) + "\n").encode()
    if fmt is Format.MARKDOWN:
        return markdown(doc).encode()
    renderers = {Format.PDF: pdf_export, Format.EXCEL: excel_export, Format.POWERPOINT: ppt_export}
    return renderers[fmt](doc, theme)
