# v0.1.0 release verification

Candidate reviewed on 2026-11-28 using synthetic data. Public release requires maintainer approval and a project license decision.

## Code review

| Finding | Resolution |
| --- | --- |
| A canceled export released the async lock before its render thread stopped. Repeated cancellation could schedule concurrent renderers. | The render slot remains occupied until work finishes. A canceled call cannot publish and concurrent calls receive `report_export_busy`. |
| Model responses were size-checked after automatic decompression. | The transport requests identity encoding and rejects encoded responses before reading them. It bounds the raw stream before JSON parsing. |
| The README assumed uv already knew where to find Python. | The quick start now includes a managed Python installation command. Tested in the clean Windows checkout. |
| Source builds depended on implicit packaging patterns. | The source distribution uses an explicit allowlist, excludes generated workbook/database inputs, and includes the README. The Docker build context includes the runtime prompt files and font notice. |

Reviewed workflow identity, retries, approval, cancellation, deterministic metrics, reconciliation, inbound and outbound MCP, file confinement, SQL identifiers and role restrictions, REST origin and redirect policy, archive limits, formula rejection, model inputs and output schemas, publication receipts, and package contents. Tests exercise these boundaries. The workflow's in-process identity and the local stdio host remain inside the trusted boundary. The history check inventories reachable files and scans for common secret and personal-data patterns. Pattern scans cannot prove the absence of all sensitive content.

## Verification matrix

| Path | Result | Evidence |
| --- | --- | --- |
| Windows x86-64 | PASS | CPython 3.12.14, 132 tests. Clean quick start also passed on managed Python 3.12.16. |
| Linux x86-64 | PASS | CPython 3.12.16 in a local Docker container, 132 tests. |
| macOS and Python 3.11/3.13 | UNVERIFIED | No macOS machine or separate version test in this verification run. |
| Docker runtime | PASS | Built the default image and ran the weekly command and demo with read-only root filesystem and no network. |
| PostgreSQL 17.12 | PASS | Read one synthetic row over loopback. A role with column UPDATE privileges and the database superuser were both denied. |
| CLI and clean installation | PASS | Installed with the README commands, ran the no-key demo, loaded Excel/CSV/JSON, verified all ten bilingual exports and checked an invalid source error. |
| Python distributions | PASS | Built a wheel and sdist, installed each into its own clean environment using hashed dependencies from the lock, and ran the installed CLI. The wheel installation exported all five Arabic formats and loaded all seven role instructions. |
| Local MCP SDK and Codex app-server | PASS for tested operations | Official SDK discovered 16 tools and requested and exported a verified report. Codex 0.171.0-alpha.13 discovered the same 16 tools. Agent tool calls made through Codex itself remain unverified. |
| ChatGPT, Claude Desktop, Claude Code, VS Code Copilot | UNVERIFIED | No verified tool call using these clients. |
| Arabic PDF | PASS | Visually verified the three pages, Arabic shaping and right-to-left layout. |
| Arabic in Microsoft Excel and PowerPoint | BLOCKED | Native visual verification remains incomplete. File-level text, direction, content and chart checks pass. |
| Hosted GitHub Actions | UNVERIFIED | Local workflow lint passed. No configured GitHub remote or hosted run. |

Ruff, strict mypy, actionlint, lock consistency and installed dependency checks passed. The audit found no known advisories for the resolved dependency set. The reachable Git history contained the synthetic fixtures, the public upstream font and project aliases. Gitleaks found no secrets, and manual review of the email-like fixture confirmed a reserved test domain.

## Report quality and performance

Ollama 0.40.18 ran `qwen2.5:0.5b` for seven roles in each of three cases (profit, break-even and loss). All 12 returned findings matched their cited fields and the deterministic aggregate. The automated reviewer released advice in all three cases. The finance model selected the same allowable operating-cost choice in every case. This establishes grounding on these fixtures and leaves comparative relevance unproven.

Forty warmed deterministic workflow calls against a preloaded snapshot had a 1.48 ms median and 2.68 ms 95th percentile. One cold Arabic export of all five formats took 5.26 seconds under Python allocation tracing, with 34.55 MiB peak traced allocations. This excludes native buffers, operating system memory and Ollama RSS. Model-assisted calls took 4.11–9.99 seconds in this run on one Windows machine.

## Release gate

- Confirm the distribution license and authority to license the existing project. [Licensing proposal and inventory](LICENSING.md)
- Review the precise compatibility claims above. GitHub-hosted CI and native Arabic Office rendering have pending verification.
- Approve repository visibility and publication separately. Model weights, generated/private reports and local environments are outside the source distribution.

## خلاصة عربية

نجحت المجموعة الكاملة على Windows وLinux. نجح Docker محليًا، ونجحت قراءة PostgreSQL بدور محدود. اختُبرت الاستنتاجات على الربح والتعادل والخسارة. تطابقت النتائج مع الأدلة، بينما اختار النموذج الملاحظة المالية نفسها في الحالات الثلاث. تبقى موافقة الرخصة والنشر، ونتيجة CI المستضاف، ومعاينة العربية داخل Office معلّقة.
