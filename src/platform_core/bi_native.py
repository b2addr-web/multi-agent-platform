"""Author native, portable PBIP, TMDL and PBIR from validated relational data."""

import base64
import gzip
import hashlib
import json
from collections.abc import Mapping
from io import BytesIO
from uuid import NAMESPACE_URL, uuid5

from .bi_analysis import Measure
from .bi_data import RELATIONSHIPS, TABLES, Dataset, csv_text

SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/"
NAME = "BusinessIntelligence"
MODEL = f"{NAME}.SemanticModel"
REPORT = f"{NAME}.Report"


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")


def schema(path: str, **values: object) -> bytes:
    return json_bytes({"$schema": f"{SCHEMA}{path}/schema.json", **values})


def lineage(name: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"urn:multi-agent-bi:{name}"))


def power_query(data: Dataset, name: str) -> str:
    spec = TABLES[name]
    csv = csv_text(spec, iter(data.rows[name])).encode("utf-8")
    compressed = BytesIO()
    with gzip.GzipFile(fileobj=compressed, mode="wb", mtime=0) as stream:
        stream.write(csv)
    encoded = base64.b64encode(compressed.getvalue()).decode("ascii")
    chunks = [encoded[index : index + 4096] for index in range(0, len(encoded), 4096)]
    # Keep data out of the expression grammar. No File.Contents, Web.Contents, or user code.
    texts = ",\n        ".join(f'"{part}"' for part in chunks)
    m_types = {"date": "type date", "text": "type text", "int": "Int64.Type"}
    types = ", ".join(f'{{"{key}", {m_types[dtype]}}}' for key, dtype in spec.columns)
    return (
        "let\n"
        f"    Encoded = Text.Combine({{\n        {texts}\n    }}),\n"
        "    Raw = Binary.Decompress(Binary.FromText(Encoded, BinaryEncoding.Base64),"
        " Compression.GZip),\n"
        f'    CSV = Csv.Document(Raw, [Delimiter=",", Columns={len(spec.columns)},'
        " Encoding=65001, QuoteStyle=QuoteStyle.Csv]),\n"
        "    Headers = Table.PromoteHeaders(CSV, [PromoteAllScalars=true]),\n"
        f'    Typed = Table.TransformColumnTypes(Headers, {{{types}}}, "en-US")\n'
        "in\n    Typed"
    )


def tabular(data: Dataset, catalog: Mapping[str, Measure]) -> dict[str, bytes]:
    root = f"{MODEL}/definition"
    tables = tuple(data.rows)
    files = {
        f"{MODEL}/definition.pbism": schema(
            "item/semanticModel/definitionProperties/1.0.0", version="4.2"
        ),
        f"{root}/database.tmdl": b"database\n\tcompatibilityLevel: 1600\n",
    }
    model = (
        "model Model\n\tculture: en-US\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
        "\tsourceQueryCulture: en-US\n\n\tannotation __PBI_TimeIntelligenceEnabled = 0\n"
    )
    files[f"{root}/model.tmdl"] = (
        model + "\n" + "".join(f"ref table '{name}'\n" for name in tables)
    ).encode()
    links: list[str] = []
    for fact, field, dimension in RELATIONSHIPS:
        if fact in data.rows:
            links.append(
                f"relationship {lineage(f'{fact}.{field}')}\n"
                "\tfromCardinality: many\n\ttoCardinality: one\n"
                "\tcrossFilteringBehavior: oneDirection\n"
                f"\tfromColumn: '{fact}'.'{field}'\n\ttoColumn: '{dimension}'.'{field}'\n"
            )
    files[f"{root}/relationships.tmdl"] = "\n".join(links).encode()
    data_types = {"int": "int64", "text": "string", "date": "dateTime"}
    for name in tables:
        spec = TABLES[name]
        lines = [f"table '{name}'", f"\tlineageTag: {lineage(name)}"]
        if name == "Calendar":
            lines.append("\tdataCategory: Time")
        if name == "Sales":
            for label, measure in catalog.items():
                lines.extend(
                    (
                        "",
                        f"\tmeasure '{label}' = {measure.dax}",
                        f"\t\tformatString: {measure.format}",
                        f"\t\tlineageTag: {lineage(label)}",
                    )
                )
        for key, dtype in spec.columns:
            lines.extend(
                (
                    "",
                    f"\tcolumn '{key}'",
                    f"\t\tdataType: {data_types[dtype]}",
                    f"\t\tsourceColumn: {key}",
                    "\t\tsummarizeBy: none",
                    f"\t\tlineageTag: {lineage(f'{name}.{key}')}",
                )
            )
            if spec.key == (key,):
                lines.append("\t\tisKey")
            if dtype == "date":
                lines.append("\t\tformatString: yyyy-MM-dd")
        lines.extend(("", f"\tpartition '{name}' = m", "\t\tmode: import", "\t\tsource ="))
        lines.extend("\t\t\t" + line for line in power_query(data, name).splitlines())
        files[f"{root}/tables/{name}.tmdl"] = ("\n".join(lines) + "\n").encode("utf-8")
    query = "EVALUATE\nROW(\n" + ",\n".join(f'    "{name}", [{name}]' for name in catalog) + "\n)\n"
    files[f"{MODEL}/DAXQueries/Reconcile.dax"] = query.encode()
    monthly = ("Total Revenue", "Gross Profit", "Net Profit", "Budget Variance", "MoM Growth")
    monthly_projection = ",\n".join(
        f'    "{name}", [{name}]' for name in monthly if name in catalog
    )
    if monthly_projection:
        files[f"{MODEL}/DAXQueries/Monthly.dax"] = (
            "EVALUATE\nSUMMARIZECOLUMNS(\n    'Calendar'[YearMonth],\n"
            + monthly_projection
            + "\n)\nORDER BY 'Calendar'[YearMonth]\n"
        ).encode()
    return files


def short_id(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:20]


def field(table: str, name: str, *, measure: bool = False) -> dict[str, object]:
    return {
        "Measure" if measure else "Column": {
            "Expression": {"SourceRef": {"Entity": table}},
            "Property": name,
        }
    }


PAGE_NAMES = (
    ("Executive Overview", "الملخص التنفيذي"),
    ("Sales Performance", "أداء المبيعات"),
    ("Financial Performance", "الأداء المالي"),
    ("Marketing Analytics", "تحليل التسويق"),
    ("Customer Analytics", "تحليل العملاء"),
    ("Forecasting & Trends", "التنبؤ والاتجاهات"),
    ("Data Quality & Validation", "جودة البيانات والتحقق"),
)

LABELS = {
    "Total Revenue": "صافي الإيرادات",
    "Gross Profit": "إجمالي الربح",
    "Net Profit": "صافي الربح",
    "Sales Orders": "الطلبات",
    "Average Order Value": "متوسط الطلب",
    "Profit Margin": "هامش الربح",
    "Total Cost": "التكاليف الإجمالية",
    "Budget Variance": "الانحراف عن الميزانية",
    "Budget Revenue": "الإيراد المستهدف",
    "Campaign Spend": "إنفاق الحملات",
    "ROAS": "عائد الإنفاق الإعلاني",
    "Customer Acquisition Cost": "تكلفة اكتساب العميل",
    "Active Customers": "العملاء النشطون",
    "Customer Retention": "الاحتفاظ بالعملاء",
    "Running Revenue": "الإيراد التراكمي",
    "Rolling 3 Month Average": "متوسط ثلاثة أشهر",
    "Scenario Revenue": "إيراد السيناريو",
    "Validated Rows": "السجلات المتحقق منها",
    "YearMonth": "الشهر",
    "Region": "المنطقة",
    "Category": "الفئة",
    "Product": "المنتج",
    "Segment": "الشريحة",
    "Channel": "القناة",
    "ChangePct": "التغير %",
    "TableName": "الجدول",
    "Rows": "السجلات",
    "EstimateMinor": "التوقع بالهللات",
    "LowerMinor": "الحد الأدنى بالهللات",
    "UpperMinor": "الحد الأعلى بالهللات",
}


def pbir(data: Dataset, catalog: Mapping[str, Measure], arabic: bool) -> dict[str, bytes]:
    files = {
        f"{NAME}.pbip": schema(
            "pbip/pbipProperties/1.0.0", version="1.0", artifacts=[{"report": {"path": REPORT}}]
        ),
        f"{REPORT}/definition.pbir": schema(
            "item/report/definitionProperties/2.0.0",
            version="4.0",
            datasetReference={"byPath": {"path": f"../{MODEL}"}},
        ),
    }
    root = f"{REPORT}/definition"
    report_schema = "item/report/definition"
    pages = [short_id(f"page{index}") for index in range(len(PAGE_NAMES))]
    files[f"{root}/version.json"] = schema(
        f"{report_schema}/versionMetadata/1.0.0", version="2.0.0"
    )
    theme = "BusinessIntelligence.json"
    resources = "RegisteredResources"
    files[f"{REPORT}/StaticResources/{resources}/{theme}"] = json_bytes(
        {
            "name": "Business Intelligence",
            "dataColors": ["#007F78", "#4663A8", "#AA5725", "#795238", "#257AAB", "#7148A5"],
            "foreground": "#172C39",
            "background": "#F5F8FC",
            "tableAccent": "#007F78",
            "good": "#187753",
            "bad": "#A53641",
            "neutral": "#AF631D",
        }
    )
    files[f"{root}/report.json"] = schema(
        f"{report_schema}/report/3.3.0",
        themeCollection={
            "customTheme": {
                "name": theme,
                "type": resources,
                "reportVersionAtImport": {"page": "2.1.0", "visual": "2.13.0", "report": "3.3.0"},
            }
        },
        resourcePackages=[
            {
                "name": resources,
                "type": resources,
                "items": [{"name": theme, "path": theme, "type": "CustomTheme"}],
            }
        ],
    )
    files[f"{root}/pages/pages.json"] = schema(
        f"{report_schema}/pagesMetadata/1.1.0", pageOrder=pages, activePageName=pages[0]
    )

    def label(name: str) -> str:
        return LABELS.get(name, name) if arabic else name

    def visual(
        page: str,
        kind: str,
        index: str,
        box: tuple[int, int, int, int],
        roles: dict[str, list[tuple[str, str, bool]]],
        *,
        heading: str | None = None,
    ) -> None:
        x, y, width, height = box
        key = short_id(f"{page}:{index}")
        projections = {
            role: {
                "projections": [
                    {
                        "field": field(table, name, measure=measure),
                        "queryRef": f"{table}.{name}",
                        "nativeQueryRef": name,
                        "displayName": label(name),
                        "active": True,
                    }
                    for table, name, measure in refs
                ]
            }
            for role, refs in roles.items()
        }
        config: dict[str, object] = {
            "visualType": kind,
            "query": {"queryState": projections},
            "drillFilterOtherVisuals": True,
        }
        if heading is not None:
            config["visualContainerObjects"] = {
                "title": [
                    {
                        "properties": {
                            "show": {"expr": {"Literal": {"Value": "true"}}},
                            "text": {"expr": {"Literal": {"Value": f"'{heading}'"}}},
                            "alignment": {"expr": {"Literal": {"Value": "'right'"}}},
                        }
                    }
                ],
            }
        files[f"{root}/pages/{page}/visuals/{key}/visual.json"] = schema(
            f"{report_schema}/visualContainer/2.13.0",
            name=key,
            position={
                "x": 1280 - x - width if arabic else x,
                "y": y,
                "width": width,
                "height": height,
                "z": len(files),
                "tabOrder": len(files),
            },
            visual=config,
        )

    def slicer(page: str, table: str, name: str, x: int) -> None:
        # A chart can share the same field label. Give slicers distinct visual IDs.
        visual(
            page, "slicer", f"slicer:{name}", (x, 22, 220, 100), {"Values": [(table, name, False)]}
        )

    def chart(
        page: str,
        kind: str,
        table: str,
        category: str,
        measures: tuple[str, ...],
        box: tuple[int, int, int, int],
    ) -> None:
        selection = [("Sales", name, True) for name in measures if name in catalog]
        if selection:
            heading = (
                "، ".join(label(name) for _, name, _ in selection) + f" حسب {label(category)}"
                if arabic
                else None
            )
            visual(
                page,
                kind,
                category,
                box,
                {"Category": [(table, category, False)], "Y": selection},
                heading=heading,
            )

    def grid(
        page: str, index: str, refs: list[tuple[str, str, bool]], box: tuple[int, int, int, int]
    ) -> None:
        visual(page, "tableEx", index, box, {"Values": refs})

    cards = (
        ("Total Revenue", "Net Profit", "Profit Margin", "Sales Orders"),
        ("Sales Orders", "Average Order Value", "Total Revenue"),
        ("Gross Profit", "Total Cost", "Net Profit", "Budget Variance"),
        ("Campaign Spend", "ROAS", "Customer Acquisition Cost"),
        ("Active Customers", "Customer Retention", "Average Order Value"),
        ("Total Revenue", "Scenario Revenue", "Rolling 3 Month Average"),
        ("Validated Rows",),
    )
    for index, page in enumerate(pages):
        values: dict[str, object] = {}
        if index == 1:
            values["filterConfig"] = {
                "filters": [
                    {
                        "name": "ProductDrillFilter",
                        "field": field("Product", "Product"),
                        "type": "Categorical",
                        "howCreated": "Drillthrough",
                    }
                ]
            }
            values["pageBinding"] = {
                "name": "ProductDrill",
                "type": "Drillthrough",
                "parameters": [
                    {
                        "name": "ProductParameter",
                        "boundFilter": "ProductDrillFilter",
                        "fieldExpr": field("Product", "Product"),
                    }
                ],
            }
        files[f"{root}/pages/{page}/page.json"] = schema(
            f"{report_schema}/page/2.1.0",
            name=page,
            displayName=PAGE_NAMES[index][arabic],
            displayOption="FitToPage",
            width=1280,
            height=720,
            **values,
        )
        if index != 6:
            slicer(page, "Calendar", "YearMonth", 24)
        for column, measure in enumerate(name for name in cards[index] if name in catalog):
            visual(
                page,
                "card",
                measure,
                (24 + 305 * column, 150, 285, 110),
                {"Values": [("Sales", measure, True)]},
            )
    slicer(pages[0], "Branch", "Region", 260)
    slicer(pages[1], "Product", "Category", 260)
    slicer(pages[5], "Scenario", "ChangePct", 260)
    chart(
        pages[0],
        "lineChart",
        "Calendar",
        "YearMonth",
        ("Total Revenue", "Budget Revenue"),
        (24, 288, 1232, 400),
    )
    chart(
        pages[1],
        "barChart",
        "Product",
        "Product",
        ("Total Revenue", "Gross Profit"),
        (24, 288, 1232, 400),
    )
    chart(
        pages[2],
        "lineChart",
        "Calendar",
        "YearMonth",
        ("Gross Profit", "Net Profit", "Budget Variance"),
        (24, 288, 1232, 400),
    )
    if "Marketing" in data.rows and "Campaign" in data.rows:
        slicer(pages[3], "Campaign", "Channel", 260)
        chart(
            pages[3],
            "columnChart",
            "Campaign",
            "Channel",
            ("Campaign Spend",),
            (24, 288, 1232, 400),
        )
    chart(
        pages[4],
        "columnChart",
        "Customer",
        "Segment",
        ("Active Customers", "Average Order Value"),
        (24, 288, 1232, 400),
    )
    chart(
        pages[5],
        "lineChart",
        "Calendar",
        "YearMonth",
        ("Total Revenue", "Rolling 3 Month Average", "Scenario Revenue"),
        (24, 288, 1232, 228 if "Forecast" in data.rows else 400),
    )
    if "Forecast" in data.rows:
        grid(
            pages[5],
            "forecast",
            [("Forecast", name, False) for name, _ in TABLES["Forecast"].columns],
            (24, 532, 1232, 160),
        )
    grid(
        pages[6],
        "checks",
        [("Quality", "TableName", False), ("Quality", "Rows", False)],
        (24, 288, 1232, 400),
    )
    return files
