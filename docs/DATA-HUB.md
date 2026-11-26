# Universal data hub | مركز تكامل البيانات

## Run the synthetic example

```sh
uv sync --locked --extra excel
uv run --no-sync python examples/build_hub_demo.py
uv run --no-sync multi-agent quality --config examples/hub.toml
uv run --no-sync multi-agent weekly --config examples/hub.toml --source weekly-hub
uv run --no-sync multi-agent weekly --config examples/hub-sqlite.toml --source weekly-sqlite
```

The generator creates two synthetic files, `sales.xlsx` and `demo.sqlite`, in `examples/hub`. It refuses to overwrite them. The [mixed profile](../examples/hub.toml) combines Excel sales rows, CSV expense rows and one JSON marketing record for ISO week `2026-W47`. Approved output has 42 orders, revenue of 1,250,000 halalas, operating cost of 700,000, campaign spend of 120,000, 16 conversions, and profit of 430,000 halalas. `lineage` maps each metric, including derived profit, to physical source IDs and 1-based record ordinals in the loaded snapshot. CSV and Excel header rows are excluded from the ordinals. SQL result order can vary between loads.

The hub requires one reporting week and `SAR`. Every source maps `record_id`, `date`, and `currency` plus its domain metrics. Supply an ISO date, an ISO week, or an Excel date cell. Amounts and counts are integers and amounts are in halalas. IDs must be unique within a domain across its listed sources. The operator must ensure sources describe nonoverlapping business records. Empty cells, missing mappings, invalid types, currencies or dates, duplicates, and missing domains block report approval. Diagnostics return issue codes and record ordinals. Known aliases provide mapping suggestions that take effect after the operator confirms the mapping in TOML.

## Configure sources

| Connector | Configuration and runtime |
| --- | --- |
| Excel | `kind = "excel"`, relative `.xlsx` path, and a sheet name. Requires the `excel` extra. Formula cells and external or active content are refused. |
| CSV | `kind = "csv"` and relative `.csv` path. Requires UTF-8 and a header row. Uses the standard library. |
| JSON | `kind = "json"` and relative `.json` path. Accepts an array of objects or `{"rows":[...]}`. Uses the standard library. |
| SQLite | `kind = "sqlite"`, relative path and a table name. Supply a closed rollback-journal export with no outstanding journal or WAL. The adapter reads an in-memory copy in query-only mode. [Example](../examples/hub-sqlite.toml) |
| PostgreSQL | `kind = "postgres"`, loopback host, database, ordinary table in `public`, and explicit environment variables for login. Install the `postgres` extra. Grant the login only `CONNECT`, schema `USAGE`, and `SELECT` on the intended data, without privileged membership or write permissions. [Example](../examples/hub-postgres.toml) |
| REST | `kind = "rest"`, allowed literal-IP origin and exact URL. Install the `data-http` extra. A single GET returns the JSON rows shape above. |
| External MCP | `kind = "mcp"`, allowed literal-IP origin, Streamable HTTP URL and tool name. Install `mcp`. The client requires the configured tool to advertise a read-only hint and accepts `structuredContent` containing only `rows`. The hint is advisory; independently trust the server. |

The [network example](../examples/hub-network.toml) shows REST and external MCP settings. Both accept optional bearer credentials via named process environment variables. The network adapters require an exact configured origin, HTTP or HTTPS loopback, or HTTPS with a public IP literal and a certificate valid for that IP. DNS names, redirects, proxies, and private non-loopback endpoints are refused. Files must be explicitly listed under an operator-controlled root. Links and traversal are refused. [Security policy](../SECURITY.md)

The local MCP process loads the hub once via `--config /absolute/path/to/hub.toml`. Its nine original tools remain available. A hub config adds `list_connector_types`, `get_source_schema` and `check_data_quality`. Use the merge ID for reporting and review and a physical source ID for schema inspection. Tool calls cannot add sources or trigger a refresh.

To use live Ollama, copy the `[ai]` section from [the Ollama example](../examples/ai-ollama.toml) into the hub config. Keep the `[hub]` section instead of `[sources]`. Install `ai` with the connector extras. Model calls receive approved aggregates. Cloud mode requires explicit aggregate-sharing opt-in.

## Add a connector

Implement an async callable `read(context: Context, spec: SourceSpec) -> Tabular`. Use the context's root, origin allowlist and deadline. Return bounded headers and rows with their original names, and leave normalization to the hub. Return fixed `HubError` codes for known failures. Use `tabular()` for object rows or enforce equivalent limits at your boundary.

```python
from platform_core.data_connectors import default_registry
from platform_core.data_hub import load_hub

registry = default_registry()
registry.add("my_adapter", read_my_adapter)
snapshot = await load_hub(settings, config_directory, registry)
```

Use the registered name as `kind`. Register the adapter at your composition root and test it against a local fixture and denied inputs. The workflow engine and reviewer stay independent of format and transport.

## Local verification

The synthetic mixed profile ran through all seven agents in deterministic mode and through Ollama 0.40.18 with `qwen2.5:0.5b` in both CLI and MCP. The independent reviewer preserved the three physical citations and approved 430,000 halalas. Integrations for REST and external MCP were exercised against local fixture servers, and SQLite was exercised against an actual synthetic database file. Live PostgreSQL verification remains pending a local instance. No external HTTPS integration was called.

## التشغيل بالعربية

نفّذ أوامر المثال أعلاه لإنشاء ملف Excel وقاعدة SQLite اصطناعيين، ثم افحص الجودة وشغّل التقرير. يدمج [الإعداد الأساسي](../examples/hub.toml) المبيعات من Excel والمصروفات من CSV والتسويق من JSON. يعرض `lineage` معرّف كل مصدر وأرقام سجلاته لكل مؤشر. يكشف المحرك النواقص والتكرار والعملات والتواريخ غير الصالحة ويحجب التقرير عند وجودها. يعتمد اقتراح ربط الأعمدة بعد تأكيده في TOML.

استخدم أمثلة [SQLite](../examples/hub-sqlite.toml) أو [PostgreSQL](../examples/hub-postgres.toml) أو [REST وMCP](../examples/hub-network.toml) حسب المصدر. تظل إعدادات المصادر والمفاتيح بيد المشغّل. تظهر أدوات التشخيص الثلاث بجانب الأدوات التسع عند اختيار إعداد المركز. يمكن إضافة قسم Ollama إلى إعداد المركز مع بقاء الحسابات والمراجعة حتمية. لإضافة موصل، طبّق واجهة القراءة وأعد صفوفًا محدودة ثم سجّل الدالة وفق المثال أعلاه.
