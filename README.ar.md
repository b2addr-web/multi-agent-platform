# نظام ذكاء اصطناعي متعدد الوكلاء

[English](README.md) · [المعمارية](ARCHITECTURE.md) · [خارطة الطريق](ROADMAP.md)

يجمع النظام بيانات المبيعات والمالية والتسويق في تقرير أسبوعي واحد يراجعه سبعة وكلاء محليًا. يمكن تشغيله من الطرفية أو عميل MCP متوافق. يعمل الوضع الافتراضي بعد التثبيت دون شبكة أو حساب أو مفتاح API.

يبني الوكيل الثامن الاختياري مشاريع Power BI محلية ويفحص الحسابات، ويضيف سبع أدوات MCP عند تفعيله. [دليل Power BI](docs/POWERBI.ar.md)

[ملاحظات الإصدار](docs/RELEASE-NOTES-v0.1.0.md) · [ربط مصادر البيانات](docs/DATA-HUB.md) · [الأمان](SECURITY.md) · [المساهمة](CONTRIBUTING.md)

[نتائج تقييم الذكاء المحلي والتحقق من Power BI](docs/AGENT-QUALITY.md)

## البدء السريع

ثبّت أداة [uv](https://docs.astral.sh/uv/getting-started/installation/)، ثم نفّذ الأوامر من مجلد المشروع. يوفر الأمر الأول Python 3.12 عند عدم توفره للأداة. تعلن الحزمة نطاق Python من 3.11 إلى 3.13.

```sh
uv python install 3.12
uv sync --locked --python 3.12
uv run --no-sync multi-agent demo
uv run --no-sync multi-agent weekly --input examples/weekly.json
```

يعرض `demo` نتائج شركتين اصطناعيتين وتصحيح خطأ في الربح ورفض قراءة تنفيذ مستأجر آخر. يقرأ `weekly` ملف JSON محليًا واحدًا بحد 64 KiB ويطبع التقرير المعتمد. اتبع بنية الملف التجريبي. المبالغ بالهللة والعملة المدعومة هي الريال السعودي. ينتج المثال 42 طلبًا وإيرادات 12,500 ريال وربحًا 4,300 ريال. رمز الخروج 2 يعني مدخلًا غير صالح و1 يعني فشل اعتماد التقرير.

لدمج Excel وCSV وJSON وإصدار تقرير واحد باللغتين، نفّذ ما يلي من مجلد المشروع.

```sh
uv sync --locked --python 3.12 --extra mcp --extra excel --extra reports
uv run --no-sync python -m examples.build_hub_demo
uv run --no-sync multi-agent quality --config examples/hub.toml
mkdir report-output
uv run --no-sync multi-agent report --config examples/hub.toml --source weekly-hub --output-dir report-output --language ar --language en --format pdf --format xlsx --format pptx --format md --format json
```

اعرض خيارات الخادم عبر `uv run --no-sync python -m platform_core.mcp_server --help`. اضبط المسارات المطلقة للمفسّر وملف الإعداد ومجلد المخرجات لدى العميل. [إعداد MCP](docs/MCP.md#التشغيل-بالعربية) · [إعداد Ollama الاختياري](docs/AI.md#التشغيل-بالعربية)

يدعم أمر `ask` طلبات واضحة بالعربية والإنجليزية للمبيعات أو المالية أو التسويق أو التقرير الشامل أو مراجعة تقرير سابق.

```sh
uv run --no-sync multi-agent ask --config examples/hub.toml --source weekly-hub --request "حلّل الوضع المالي"
uv run --no-sync multi-agent ask --config examples/hub.toml --source weekly-hub --request "راجع التقرير السابق" --review-file saved-report.json
```

يرفض الموجّه الطلبات المركبة أو الخارجة عن النطاق قبل فتح المصادر. تقبل المراجعة ملف JSON محفوظًا من `ask` أو `weekly --config`، أو تقريرًا مُصدّرًا بصيغة JSON. إذا تضمن الملف ادعاءات منظّمة تتحقق المراجعة من الدليل والمصدر والأولوية. تقتصر مراجعة النسخ السابقة على الأرقام والمصادر عند غياب هذه الادعاءات.

## كيف يُعدّ التقرير؟

```mermaid
flowchart LR
    A["الطرفية أو عميل MCP محلي"] --> M["المدير"]
    H["موصلات للقراءة"] --> D["البيانات"]
    M --> D
    D --> S["المبيعات"]
    D --> F["المالية"]
    D --> K["التسويق"]
    S --> R["التقارير"]
    F --> R
    K --> R
    R --> V["المراجع"]
    V -->|تصحيح| R
    V -->|اعتماد| E["تحقق من الملف وتصدير"]
```

| الوكيل | المسؤولية |
| --- | --- |
| المدير | يتحقق من خطة التنفيذ وينظم ترتيب الوكلاء وحدود التصحيح |
| البيانات | يوفر البيانات المعتمدة ومصادر كل مؤشر |
| المبيعات | يحسب الطلبات والإيرادات |
| المالية | يطابق تكاليف التشغيل وإنفاق الحملات وصافي الربح |
| التسويق | يحسب الإنفاق والتحويلات المسجلة |
| التقارير | يجمع مسودة التقرير ويصدّر النسخة المعتمدة |
| المراجع | يعيد احتساب المؤشرات ويفحص المصادر ويطلب التصحيح عند الحاجة |

يقرأ مركز البيانات Excel وCSV وJSON وSQLite وPostgreSQL وREST وخوادم MCP الخارجية المصرّح بها. [دليل الموصلات والأمثلة](docs/DATA-HUB.md#التشغيل-بالعربية)

## تصدير التقارير المعتمدة

تتيح إضافة `reports` تصدير PDF وExcel وPowerPoint محليًا. يدعم النظام أيضًا Markdown وJSON، ويمكنه إنتاج الصيغ العربية والإنجليزية من تنفيذ واحد. يشرح [دليل التقارير](docs/REPORTING.ar.md) إعداد CLI وMCP والقوالب والبيانات التجريبية.

[![معاينة للتقرير الاصطناعي بالعربية](docs/media/report-ar.png)](docs/media/report-ar.png)

[معاينة التقرير بالإنجليزية](docs/media/report-en.png)

## Docker

```sh
docker build --tag multi-agent-local .
docker run --rm --network none --read-only multi-agent-local
docker run --rm --network none --read-only multi-agent-local weekly --input /opt/app/examples/weekly.json
```

يحتاج بناء الصورة إلى تنزيل الصورة الأساسية والاعتمادات المقفلة. يعمل الأمر داخل الحاوية بمستخدم غير جذري. لتمرير بياناتك، اربط الملف المحدد وحده للقراءة فقط ومرّر مساره داخل الحاوية إلى `--input`.

## التطوير

```sh
uv sync --locked --python 3.12 --all-extras
uv run --no-sync pytest
uv run --no-sync ruff check .
uv run --no-sync mypy
```

يبقى FastAPI اختياريًا لنقاط الصحة والتوثيق، ومحوّل OpenAI اختياريًا لمستخدمي واجهة Python.

## أدوات MCP المحلية

| الأداة | وظيفتها |
| --- | --- |
| `list_agents` | تعرض الوكلاء السبعة |
| `get_agent_info` | تعرض نطاق الوكيل |
| `list_data_sources` | تسرد المصادر المصرّح بها |
| `analyze_sales` | تحلل المبيعات الأسبوعية |
| `analyze_finance` | تحلل الأرقام المالية |
| `analyze_marketing` | تحلل بيانات التسويق |
| `generate_business_report` | تشغّل الوكلاء السبعة |
| `review_report` | تطابق التقرير مع البيانات الأصلية |
| `run_demo` | تشغّل التجربة الاصطناعية |
| `list_connector_types` | تعرض الموصلات عند تفعيل مركز البيانات |
| `get_source_schema` | تعرض مخطط المصدر وربط الأعمدة |
| `check_data_quality` | تعرض نتيجة التحقق من المصادر |
| `request_approved_report` | تنشئ تقريرًا معتمدًا في الجلسة |
| `export_approved_report` | تتحقق من ملف بصيغة ولغة محددتين وتحفظه محليًا |
| `get_report_status` | تعرض الاعتماد وإيصالات التصدير |
| `get_report_review` | تعرض نتائج المراجعة والتصحيحات والمصادر |

تظهر تسع أدوات في التشغيل الأساسي. يضيف إعداد مركز البيانات ثلاث أدوات، ويضيف `--report-output` الأدوات الأربع الأخيرة.

## الأوضاع والتوافق

يحسب الوضع الحتمي الأرقام ويراجعها في Python. عند تفعيل Ollama، يختار النموذج الاستنتاجات المدعومة من خيارات محددة، وتظل الأرقام وصياغة الوثائق حتمية. يتطلب اختيار مزود سحابي إعدادًا صريحًا وإذنًا بمشاركة الأرقام المجمعة. [دليل الأوضاع](docs/AI.md#التشغيل-بالعربية)

| المسار | دليل التوافق |
| --- | --- |
| Windows وLinux | [سجل التحقق من الإصدار](docs/RELEASE-QA.md) |
| macOS | UNVERIFIED |
| عميل SDK وCodex | [مصفوفة عمليات MCP المختبرة](docs/MCP-COMPATIBILITY.md) |
| ChatGPT وClaude Desktop وClaude Code وVS Code Copilot | UNVERIFIED إلا حيث توضّح المصفوفة نتيجة فعلية |
| التقارير باللغتين | فحص آلي للصيغ الخمس. يتابع سجل التحقق معاينة Office داخل التطبيقات |
| GitHub Actions | جرى تجهيز سير العمل وفحصه محليًا. التشغيل المستضاف غير متحقق |

يدعم التقرير أسبوعًا واحدًا بالريال السعودي. يعمل MCP محليًا عبر `stdio`، وتبقى موافقات التقارير في ذاكرة الجلسة. راجع [حدود الأمان والعزل](SECURITY.md).

راجع [توافق عملاء MCP](docs/MCP-COMPATIBILITY.md)، و[المساهمة](CONTRIBUTING.md)، و[الأمان](SECURITY.md)، و[سجل التغييرات](CHANGELOG.md)، و[رخصة Apache 2.0](LICENSE)، و[إشعارات التراخيص](NOTICE).
