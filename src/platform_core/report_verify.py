"""Reopen generated documents and compare visible values and native chart data."""

import math
import re
from collections import Counter
from decimal import Decimal
from io import BytesIO
from xml.etree.ElementTree import fromstring
from zipfile import ZipFile

from .json_input import load_json
from .report_document import Document, Format, ReportError, money
from .report_render import (
    CHART_HEIGHT,
    PDF_EVIDENCE_PER_PAGE,
    chart_bounds,
    deck_text,
    excel_values,
    json_payload,
    markdown,
    metric_rows,
    source_rows,
)

MAX_DOCUMENT_BYTES = 4 * 1024 * 1024


def require(condition: object) -> None:
    if not condition:
        raise ReportError("export_verification_failed")


def _ooxml(blob: bytes, *, nested: bool = False) -> list[bytes]:
    workbooks = []
    with ZipFile(BytesIO(blob)) as archive:
        entries = archive.infolist()
        require(len(entries) <= 150 and sum(part.file_size for part in entries) < 12_000_000)
        for item in entries:
            name = item.filename.casefold()
            require(
                not any(
                    part in name
                    for part in (
                        "vbaproject",
                        "externallink",
                        "macrosheet",
                        "activex",
                        "oleobject",
                    )
                )
            )
            if name.endswith(".rels"):
                for rel in fromstring(archive.read(item)):
                    require(rel.get("TargetMode", "").casefold() != "external")
            if name.endswith(".xlsx"):
                require(not nested and name.startswith("ppt/embeddings/"))
                data = archive.read(item)
                _ooxml(data, nested=True)
                workbooks.append(data)
    return workbooks


def _decimal(value: object) -> Decimal:
    require(type(value) in (int, float))
    return Decimal(str(value))


def _verify_excel(blob: bytes, doc: Document) -> None:
    from openpyxl import load_workbook  # type: ignore[import-untyped]

    require(not _ooxml(blob))
    book = load_workbook(BytesIO(blob), read_only=False, data_only=False, keep_links=False)
    try:
        require(book.sheetnames == ["Overview", "Evidence"])
        require(book.properties.creator == "Multi-Agent Reporting")
        require(book.properties.lastModifiedBy == "Multi-Agent Reporting")
        overview, evidence = book["Overview"], book["Evidence"]
        require(overview["B2"].alignment.readingOrder == 1)
        for sheet, expected in zip((overview, evidence), excel_values(doc), strict=True):
            require(bool(sheet.sheet_view.rightToLeft) == doc.rtl)
            require(sheet.max_row == len(expected) and sheet.max_column <= 3)
            for index, values in enumerate(expected, 1):
                for col, cell in enumerate(sheet[index]):
                    require(cell.data_type != "f" and cell.hyperlink is None)
                    value = values[col] if col < len(values) else None
                    require(cell.value == value)
        require(len(overview._charts) == 1 and not evidence._charts)
        chart = overview._charts[0]
        require(all(bool(p.pPr.rtl) == doc.rtl for p in chart.title.tx.rich.p))
        (series,) = chart.series
        require(series.val.numRef.f == "'Overview'!$B$6:$B$9")
        require(series.cat.strRef.f == "'Overview'!$A$6:$A$9")
        require(
            [point.v for point in series.cat.strRef.strCache.pt]
            == [metric.label for metric in doc.chart]
        )
        require(
            [_decimal(point.v) for point in series.val.numRef.numCache.pt]
            == [money(metric.value) for metric in doc.chart]
        )
        require(
            [_decimal(overview.cell(i, 2).value) for i in range(6, 10)]
            == [money(metric.value) for metric in doc.chart]
        )
    finally:
        book.close()


def _verify_powerpoint(blob: bytes, doc: Document) -> None:
    from openpyxl import load_workbook
    from pptx import Presentation
    from pptx.oxml.ns import qn

    books = _ooxml(blob)
    require(len(books) == 1)
    ppt = Presentation(BytesIO(blob))
    require(ppt.core_properties.author == "Multi-Agent Reporting")
    require(ppt.core_properties.title == doc.title)
    require(len(ppt.slides) == 5)
    for slide, expected in zip(ppt.slides, deck_text(doc), strict=True):
        require(
            [shape.text_frame.text for shape in slide.shapes if shape.has_text_frame] == expected
        )
        for shape in slide.shapes:
            if shape.has_text_frame:
                for p in shape.text_frame.paragraphs:
                    rtl_text = doc.rtl and p.text != doc.approved.week
                    require(p._p.get_or_add_pPr().get("rtl") == ("1" if rtl_text else "0"))
    (table,) = [shape.table for shape in ppt.slides[1].shapes if shape.has_table]
    require(table._tbl.tblPr.get("rtl") == ("1" if doc.rtl else "0"))
    require(
        [[table.cell(i, j).text for j in range(3)] for i in range(7)]
        == [list(doc.columns), *[list(row) for row in metric_rows(doc)]]
    )
    (chart,) = [shape.chart for shape in ppt.slides[2].shapes if shape.has_chart]
    axis_ids = {int(el.attrib["val"]) for el in chart._chartSpace.iter(qn("c:axId"))}
    linked_ids = {int(el.attrib["val"]) for el in chart._chartSpace.iter(qn("c:crossAx"))}
    require(len(axis_ids) == 2 and linked_ids == axis_ids)
    require(all(0 <= i <= 0xFFFFFFFF for i in axis_ids))
    categories = [metric.label for metric in doc.chart]
    values = [money(metric.value) for metric in doc.chart]
    require([item.label for item in chart.plots[0].categories] == categories)
    require([_decimal(value) for value in chart.series[0].values] == values)
    book = load_workbook(BytesIO(books[0]), data_only=False, keep_links=False)
    try:
        rows = list(book.active.values)
        require(len(rows) == 5)
        require([r[0] for r in rows[1:]] == categories)
        require([_decimal(r[1]) for r in rows[1:]] == values)
        require(all(cell.data_type != "f" for row in book.active for cell in row))
    finally:
        book.close()


def _verify_pdf(blob: bytes, doc: Document) -> None:
    from pypdf import PdfReader
    from pypdf.generic import ArrayObject, IndirectObject, TextStringObject

    pdf = PdfReader(BytesIO(blob), strict=True)
    require(not pdf.is_encrypted and 2 <= len(pdf.pages) <= 8)
    require(
        pdf.metadata
        and pdf.metadata.title == doc.title
        and pdf.metadata.author == "Multi-Agent Reporting"
    )
    require(not {"/AA", "/Names", "/AF"} & pdf.root_object.keys())
    action = pdf.root_object.get("/OpenAction")
    if action is not None:
        require(isinstance(action, ArrayObject) and len(action) >= 2)
        require(isinstance(action[0], IndirectObject) and action[1] in ("/Fit", "/FitH"))
        require(action[0] == pdf.pages[0].indirect_reference)
    require(pdf.root_object.get("/Lang") == doc.language.value)
    marked: list[str] = []
    for page in pdf.pages:
        require(not page.get("/Annots"))
        content = page.get_contents()
        assert content is not None
        actual: str | None = None
        visible = False
        for arguments, operator in content.operations:
            if operator == b"BDC":
                value = arguments[1].get("/ActualText")
                require(arguments[0] == "/Span" and isinstance(value, TextStringObject))
                require(actual is None)
                actual = str(value)
                visible = False
            elif operator in (b"Tj", b"TJ"):
                require(actual is not None)
                visible = True
            elif operator == b"EMC":
                require(actual is not None and visible)
                assert actual is not None
                marked.append(actual)
                actual = None
        require(actual is None)

    def cells(row: tuple[str, str, str]) -> tuple[str, ...]:
        return tuple(reversed(row)) if doc.rtl else row

    expected_text = [
        doc.title,
        doc.period,
        doc.approved.week,
        doc.summary_title,
        doc.summary,
        doc.metrics_title,
        *cells(doc.columns),
        *(cell for row in metric_rows(doc) for cell in cells(row)),
        doc.chart_title,
        *(f"{item.label}  {item.display}" for item in doc.chart),
        *(value for note in doc.notes for value in note),
        doc.evidence_title,
        *doc.approved.sources,
        doc.review_title,
        doc.review,
    ]
    if doc.approved.evidence:
        expected_text.extend((doc.evidence_title, *cells(doc.evidence_columns)))
        for i, (label, source, count) in enumerate(source_rows(doc)):
            if i and i % PDF_EVIDENCE_PER_PAGE == 0:
                expected_text.extend(cells(doc.evidence_columns))
            expected_text.extend(cells((label, source, str(count))))
    require(marked == expected_text)

    first = pdf.pages[0].extract_text()
    require(doc.approved.week in first)
    expected_nums = Counter(item.display for item in (*doc.metrics, *doc.chart))
    # Some PDF readers insert a space after the sign when extracting a separate RTL cell.
    extracted = re.findall(r"- *\d[\d,]*(?:\.\d+)?|(?<![\w.-])\d[\d,]*(?:\.\d+)?", first)
    observed = Counter(value.replace(" ", "") for value in extracted)
    require(all(observed[number] >= count for number, count in expected_nums.items()))
    stream = pdf.pages[0].get_contents()
    require(stream is not None)
    assert stream is not None
    points = 72 / 25.4
    rects = [
        (float(args[0]), float(args[2]))
        for args, op in stream.operations
        if op == b"re" and math.isclose(abs(float(args[3])), CHART_HEIGHT * points, abs_tol=0.03)
    ]
    expected = [
        (105 if sign > 0 else 105 - width, width) for width, sign in chart_bounds(doc) if width
    ]
    require(len(rects) == len(expected))
    for (x, width), (target_x, target_width) in zip(rects, expected, strict=True):
        require(math.isclose(x, target_x * points, abs_tol=0.03))
        require(math.isclose(width, target_width * points, abs_tol=0.03))


def verify(blob: bytes, fmt: Format, doc: Document) -> None:
    require(0 < len(blob) <= MAX_DOCUMENT_BYTES)
    try:
        if fmt is Format.JSON:
            require(load_json(blob) == json_payload(doc))
        elif fmt is Format.MARKDOWN:
            require(blob.decode() == markdown(doc))
        elif fmt is Format.EXCEL:
            _verify_excel(blob, doc)
        elif fmt is Format.POWERPOINT:
            _verify_powerpoint(blob, doc)
        elif fmt is Format.PDF:
            _verify_pdf(blob, doc)
    except ImportError:
        raise ReportError("install_reports_extra") from None
    except ReportError:
        raise
    except Exception:
        raise ReportError("export_verification_failed") from None
