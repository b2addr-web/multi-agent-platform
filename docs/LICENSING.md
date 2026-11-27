# Licensing proposal | مقترح الرخصة

**Recommendation: Apache-2.0**, subject to maintainer approval and confirmation of rights in the existing source. It provides an explicit contributor patent grant and a patent-litigation termination clause, and defines rules for preserving notices and identifying modified files. **MIT** is a shorter permissive option with copyright and license notice retention, and has no explicit patent grant in its text.

التوصية هي Apache 2.0 لوجود منح صريح لبراءات المساهمين وقواعد واضحة للإشعارات عند التوزيع. أما MIT فهي أقصر وتطلب الاحتفاظ بإشعار الحقوق ونص الرخصة. اعتماد الرخصة وإضافة نصها الرسمي وبيانات الحزمة متوقف على موافقة صاحب الحقوق.

[MIT official text](https://opensource.org/license/mit) · [Apache-2.0 official text](https://www.apache.org/licenses/LICENSE-2.0)

## Dependency review

The v0.1.0 review covers all 95 locked entries other than the project itself. [Locked dependency license inventory](DEPENDENCY-LICENSES.md)

Reviewed license metadata for the installed Windows Python environment with all extras on 2026-11-26. The following is a release-preparation inventory of direct dependencies and consequential transitives. Record separate reviews for any future connector, model weights, or additional artifacts.

| Scope | Component | Declared license |
| --- | --- | --- |
| Default CLI | Pydantic, pydantic-core, annotated-types, typing-inspection | MIT |
| Default CLI | typing-extensions | PSF-2.0 |
| Optional HTTP | FastAPI | MIT |
| Optional HTTP | Starlette, Uvicorn | BSD-3-Clause |
| Optional OpenAI | openai-agents, MCP SDK and mcp-types | MIT |
| Optional OpenAI | openai | Apache-2.0 |
| Optional OpenAI | certifi | MPL-2.0 |
| Optional PostgreSQL | SQLAlchemy, asyncpg | MIT, Apache-2.0 respectively |
| Optional PostgreSQL | greenlet | MIT AND PSF-2.0 |
| Development | Pytest, Ruff, Mypy, HTTPX | MIT for the first three, BSD for HTTPX |
| Development and build | pip-audit, pathspec, Hatchling | Apache-2.0, MPL-2.0, MIT respectively |
| Tooling | uv | MIT OR Apache-2.0 |

The default CLI has no dependency on the model SDK or HTTP extras. The optional MCP server declares the official MIT-licensed `mcp==2.3.0` SDK directly. The same version was already resolved transitively via the OpenAI extra. [Official SDK release](https://github.com/modelcontextprotocol/python-sdk/releases/tag/v2.3.0)

The optional AI extra uses the existing HTTPX dependency for REST requests. Model weights and Ollama are external runtime components and are not bundled. Review each selected model's distribution terms independently. [Qwen2.5 0.5B model card](https://ollama.com/library/qwen2.5:0.5b)

The optional Excel extra adds openpyxl (MIT), its et-xmlfile dependency (MIT), and defusedxml (PSF). The hub uses the existing HTTPX, MCP SDK, and asyncpg extras for network and PostgreSQL access. [openpyxl package metadata](https://pypi.org/project/openpyxl/3.1.5/)

## Optional report exporters

The reporting extra declares fpdf2 (LGPL-3.0-only), uharfbuzz (Apache 2.0),
pypdf (BSD-3-Clause), openpyxl (MIT) and python-pptx (MIT). The locked
Windows installation also includes FontTools (MIT), Pillow (MIT-CMU), lxml
(BSD-3-Clause), and XlsxWriter (BSD-2-Clause). Dependencies are installed
separately through the optional extra. Review LGPL and bundled native-library
obligations if distributing an installer or an image with the full extra.

The embedded [Noto Sans Arabic font](https://github.com/google/fonts/tree/main/ofl/notosansarabic)
ships with its own [SIL Open Font License](../src/platform_core/report_assets/OFL.txt).
The unmodified TTF has SHA-256
`63111b5b2e074dd48cc67692e0a2726d86ee94c1c37fe8598257b7b4e87e869e`.
لا تحدد رخصة الخط أو اعتماداته رخصة المشروع، ويظل اعتماد رخصة المشروع معلقًا.

Before distributing any package or image, verify the shipped license texts, platform-specific wheels and native components, and preserve notices as required. Review the Docker Python base and OS packages separately. For any distributed MPL-covered files, review file-level source and notice obligations. Windows package metadata alone does not cover those release artifacts. [MPL FAQ](https://www.mozilla.org/en-US/MPL/2.0/FAQ/)
