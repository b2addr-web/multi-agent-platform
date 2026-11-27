# Reviewed business report exports

[دليل التصدير بالعربية](REPORTING.ar.md)

The seven-agent workflow calculates and reviews the weekly snapshot. The publication layer checks the approved totals and scoped citations again, then builds a localized document from fixed sections. The report carries weekly coverage, executive summary, six KPIs, sales, finance, marketing, financial bars, detected blocking issues or coverage constraints, a recommendation tied to the evidence, data sources and review outcome. Growth and trend claims require historical evidence and are absent from the current weekly exporter.

## CLI

```sh
uv sync --locked --extra excel --extra reports
uv run --no-sync python -m examples.build_hub_demo
mkdir report-output
uv run --no-sync multi-agent report --config examples/hub.toml --source weekly-hub --output-dir report-output --language en --language ar --format pdf --format xlsx --format pptx --format md --format json
```

The output directory must already exist. The command runs the agent workflow once and reuses the approved snapshot for every format and language. For a different palette, pass `--theme examples/report-theme.toml`. Template TOML accepts three six-digit RGB colors. Layouts and bilingual wording live in `report_render.py` and `report_document.py`. Outputs share an execution ID and produce receipts with SHA-256 digests. Each file is published independently, so earlier verified outputs survive a later export failure.

PDF embeds a shaped Noto Sans Arabic font and draws vector bars. The workbook and deck contain editable native charts. Arabic workbook sheets, PowerPoint text and tables use RTL. Markdown includes an RTL marker whose rendering depends on the viewer. JSON uses logical Unicode, a direction field and integer halalas, while the visible document amounts and Office chart values are in SAR.

## MCP

```sh
uv sync --locked --extra mcp --extra excel --extra reports
uv run --no-sync python -m platform_core.mcp_server --config examples/hub.toml --report-output report-output
```

Use absolute paths in a client configuration. An optional `--report-theme` is selected by the operator at startup. The four tools are registered only when an output directory is provided.

| Tool | Arguments |
| --- | --- |
| `request_approved_report` | `{"source_id":"weekly-hub"}` |
| `export_approved_report` | `{"report_id":"<returned UUID>","format":"pdf","language":"ar"}` |
| `get_report_status` | `{"report_id":"<returned UUID>"}` |
| `get_report_review` | `{"report_id":"<returned UUID>"}` |

The MCP process holds up to 24 approvals in memory. Restarting releases the catalog, while existing files remain on disk. The client receives the basename, digest and review status. A malicious tool input cannot specify a filesystem path, upload report content or overwrite an export. Use a private writable output directory on a filesystem that supports hard links.

Every file is reopened by the publication verifier before release. It checks document values and chart data, formulas or external relationships, and static metadata. A bounded temporary file is re-read from disk and atomically linked to its final name. Evidence contains configured IDs and record counts. Raw records, authentication settings and free-form model advice are excluded from exports. With a configured Ollama model, model assistance remains subject to the existing evidence checks. Exports use deterministic values and wording across model modes.
