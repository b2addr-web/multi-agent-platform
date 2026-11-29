# Local MCP server | خادم MCP المحلي

[العربية](#التشغيل-بالعربية) · [Client transport matrix](MCP-COMPATIBILITY.md)

## Install and configure

```sh
uv sync --locked --extra mcp
uv run --no-sync python -m platform_core.mcp_server --help
```

The official MCP Python SDK is pinned to 2.3.0. The base CLI can still be installed with `uv sync --locked`. Configure your client to run the Python interpreter from that project environment and supply the following arguments. On Windows use an absolute path ending in `.venv/Scripts/python.exe`; forward slashes work in JSON and TOML paths.

```text
-m platform_core.mcp_server --root /absolute/path/to/examples --source example-weekly=weekly.json
```

`--source` may be repeated at startup. Each mapping is an ID and a relative JSON path within the operator-controlled root. The file must match [the weekly schema](../examples/weekly.json), including the same `source_id`. The server loads snapshots once and reads no paths from tool arguments. Restart it to pick up changed snapshots. A configuration with no sources still supports the agent catalog and the synthetic demo. It is normal for the process to wait silently for protocol messages when launched directly.

## Client setup

Edit the placeholders in a copy of the sample. Merge it into the relevant configuration location without replacing other servers.

| Client | Configuration |
| --- | --- |
| Claude Desktop | Merge [the sample](../examples/mcp/claude-desktop.json) into `claude_desktop_config.json` and restart. On Windows this is typically in `%APPDATA%/Claude`, and on macOS under `~/Library/Application Support/Claude`. |
| Claude Code | Merge [the sample](../examples/mcp/claude-code.mcp.json) into a project `.mcp.json` and approve the launch if prompted, or use `claude mcp add --transport stdio multi-agent-local -- <python> <args...>`. |
| Codex | Merge [the TOML sample](../examples/mcp/codex.toml) into your Codex config, or enter the same command and arguments in MCP settings. Restart and use `/mcp` to inspect the connection where available. |
| VS Code | Merge [the workspace sample](../examples/mcp/vscode.mcp.json) into `.vscode/mcp.json` and start the server from the MCP UI. Approve the local launch through workspace trust where required. |
| ChatGPT | [Desktop manifest fragment](../examples/mcp/chatgpt-desktop/mcp.json) for an eligible local plugin test. Add it to the root of a valid portable plugin and follow the desktop-only guidance; it is a configuration sample, not an installable plugin package. The web custom-connection UI expects a remote URL or a supported tunnel and cannot use the stdio executable directly. |

See the [official references and distinctions](MCP-COMPATIBILITY.md). These examples do not configure any cloud endpoint, tunnel, client account, or plugin publication.

An operator can point `--config` at a [data hub profile](DATA-HUB.md). The nine tools remain available, and the hub adds three diagnostics for connector types, source schema and data quality. It does not accept client-directed source edits or refresh.

## Try the tools

1. Call `list_agents` and `get_agent_info` with `{"agent_id":"reviewer"}` to inspect the roles and their effective capabilities.
2. Call `list_data_sources` and then provide `{"source_id":"example-weekly"}` to `analyze_sales`, `analyze_finance`, or `analyze_marketing`. Expect 42 orders, profit of 430000 halalas, and 16 conversions respectively.
3. Call `generate_business_report` with the same source. To independently check it, pass its nested `report` and `sources` alongside `source_id` to `review_report`. Adding 100000 halalas to `profit_halalas` returns `profit_mismatch`. The review tool returns findings. Correction and re-review run inside the report workflow when the reviewer rejects a draft.
4. Call `run_demo` without arguments to see an intentionally wrong draft corrected, and a cross-tenant read denied. The demo uses built-in synthetic data.

```mermaid
flowchart LR
  Client["MCP client"] <-->|stdio| Server["Local SDK server"]
  Allowed["Startup snapshot allowlist"] --> Server
  Server --> Manager --> Workers["Scoped workers"]
  Workers --> Reviewer
  Reviewer -->|Verified output or findings| Server
  Reviewer -->|Bounded correction| Workers
```

The default server uses deterministic code and the simulated planner. Client-side LLM conversation and tool selection are independent. To enable internal model suggestions for the report tool, opt in with the `ai` extra and an operator-owned `--config` as described in the [AI guide](AI.md). Tools cannot select providers or credentials. If your client uses a cloud model, only expose outputs you are permitted to share.

## Troubleshooting

- **Disconnected at startup** — check the interpreter and optional extra, then verify the startup root, JSON schema, and relative paths. Errors go to stderr; stdout is reserved for MCP frames.
- **Empty source list** — add explicit startup mappings and restart the server. The server never scans directories.
- **`invalid_arguments` or `source_not_available`** — pass an ID from `list_data_sources`. File paths, extra arguments, and unknown source IDs are rejected.
- **`tool_timeout` or `server_busy`** — let the client finish or cancel the active calls. Workflow calls have an execution deadline and the server accepts at most four concurrent tool calls.

## التشغيل بالعربية

ثبّت الإضافة باستخدام `uv sync --locked --extra mcp`. اختر ملف إعداد العميل من الجدول واضبط مسار Python المطلق ومجلد `examples`. يطلق العميل العملية عبر `stdio`؛ لا يحتاج الخادم منفذًا أو استضافة. في Windows يكون المسار داخل `.venv/Scripts/python.exe`. يمكن تشغيل الفهرس والتجربة الاصطناعية بلا مصادر، وتُقرأ مصادر التحليل المحددة عند بدء العملية.

جرّب الطلبات التالية مع المصدر `example-weekly`:

- «حلّل المبيعات لهذا المصدر» لاستخدام `analyze_sales`.
- «اعرض تكاليف التشغيل والربح» لاستخدام `analyze_finance`.
- «حلّل إنفاق الحملات والتحويلات» لاستخدام `analyze_marketing`.
- «أنشئ تقريرًا أسبوعيًا مُراجعًا» لاستخدام `generate_business_report`. ويمكن فحص التقرير عبر `review_report` بإرسال التقرير ومصادره.

إذا انقطع الاتصال عند البدء، راجع مسار المفسّر واعتماد MCP وإعدادات المصدر في سجل `stderr` الخاص بالعميل. إذا لم يظهر مصدر، تحقق من مطابقة المعرّف داخل JSON وإعادة تشغيل العملية. لا تمرر مسارات ملفات عبر المحادثة. المحرك يحسب الأرقام حتميًا، وأي نموذج يستخدمه العميل في المحادثة يعمل بصورة منفصلة عن الخادم.
## Report publication

The optional report tools appear when `--report-output` is configured. See the
[English reporting guide](REPORTING.md) and [دليل التصدير](REPORTING.ar.md).

## Complete tool catalog

| Configuration | Tools |
| --- | --- |
| Base stdio | `list_agents`, `get_agent_info`, `list_data_sources`, `analyze_sales`, `analyze_finance`, `analyze_marketing`, `generate_business_report`, `review_report`, `run_demo` |
| Data hub | `list_connector_types`, `get_source_schema`, `check_data_quality` |
| Report output | `request_approved_report`, `export_approved_report`, `get_report_status`, `get_report_review` |
| Power BI | `inspect_data_model`, `generate_powerbi_project`, `generate_dax_measures`, `validate_dax_measures`, `analyze_business_trends`, `forecast_business_performance`, `review_powerbi_project` |

To expose all 23 tools, configure the hub with `--config`, specify
`--report-output`, and supply both `--powerbi-data` and `--powerbi-output`.
Use approved absolute paths at client startup. [Power BI guide](POWERBI.md)
