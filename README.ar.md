# نظام ذكاء اصطناعي متعدد الوكلاء

[English](README.md) · [المعمارية](ARCHITECTURE.md) · [خارطة الطريق](ROADMAP.md)

يعمل النظام من الطرفية ويولّد تقريرًا أسبوعيًا عبر سبعة وكلاء. الحسابات حتمية وتصنيف الطلب محاكاة محلية. بعد تثبيت الاعتمادات تعمل الأوامر الافتراضية دون شبكة أو حساب أو مفتاح API.

## التثبيت والتشغيل

ثبّت Python من 3.11 إلى 3.13 وأداة [uv](https://docs.astral.sh/uv/getting-started/installation/)، ثم نفّذ الأوامر من مجلد المشروع.

```sh
uv sync --locked --python 3.12
uv run --no-sync multi-agent demo
uv run --no-sync multi-agent weekly --input examples/weekly.json
```

يعرض `demo` نتائج شركتين اصطناعيتين وتصحيح خطأ في الربح ورفض قراءة تنفيذ مستأجر آخر. يقرأ `weekly` ملف JSON محليًا واحدًا بحد 64 KiB ويطبع التقرير المعتمد. اتبع بنية الملف التجريبي. المبالغ بالهللة والعملة المدعومة هي الريال السعودي. ينتج المثال 42 طلبًا وإيرادات 12,500 ريال وربحًا 4,300 ريال. رمز الخروج 2 يعني مدخلًا غير صالح و1 يعني فشل اعتماد التقرير.

## تصدير التقارير المعتمدة

تتيح إضافة `reports` تصدير PDF وExcel وPowerPoint محليًا. يدعم النظام أيضًا Markdown وJSON، ويمكنه إنتاج الصيغ العربية والإنجليزية من تنفيذ واحد. يشرح [دليل التقارير](docs/REPORTING.ar.md) إعداد CLI وMCP والقوالب والبيانات التجريبية.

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

## MCP المحلي

ثبّت الإضافة الاختيارية عبر `uv sync --locked --extra mcp`. يطلق العميل المتوافق `python -m platform_core.mcp_server` عبر `stdio`. راجع [دليل الإعداد](docs/MCP.md#التشغيل-بالعربية) لاختيار مصادر البيانات وإعداد العميل.

يوضح [دليل مركز البيانات](docs/DATA-HUB.md#التشغيل-بالعربية) دمج المبيعات والمالية والتسويق، وفحص الجودة، وتتبع السجلات التي ساهمت في كل مؤشر.

تتيح إضافة `ai` اختيار Ollama محليًا أو مزود خارجي صراحةً. الوضع الافتراضي حتمي. يشرح [دليل الذكاء الاختياري](docs/AI.md#التشغيل-بالعربية) الإعداد والحدود ومتغيرات المفاتيح.

راجع [توافق عملاء MCP](docs/MCP-COMPATIBILITY.md)، و[المساهمة](CONTRIBUTING.md)، و[الأمان](SECURITY.md)، و[سجل التغييرات](CHANGELOG.md)، و[مقترح الرخصة](docs/LICENSING.md).
