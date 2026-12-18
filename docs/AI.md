# Optional model intelligence | الذكاء الاختياري

## Select a mode

The CLI and MCP use the deterministic engine by default. Its weekly report works offline after installation and needs no model credentials. Model modes are explicit operator settings and never switch providers on failure.

| TOML mode | Provider | Runtime requirements |
| --- | --- | --- |
| `deterministic` | None | Base installation |
| `local-ai` | `ollama` | Install the `ai` extra, run Ollama locally, and download a compatible local model |
| `cloud-ai` | `openai`, `anthropic`, `gemini`, `openai-compatible` | Install the `ai` extra, choose a structured-output-capable model, explicitly enable `share_aggregates`, and provide your own key |
| `simulated` | `fake` | Base installation. Test-only choices and simulated token counters |

```sh
uv sync --locked
uv run --no-sync multi-agent weekly --config examples/ai.toml --source example-weekly

uv sync --locked --extra ai
ollama pull qwen2.5:0.5b
uv run --no-sync multi-agent weekly --config examples/ai-ollama.toml --source example-weekly
```

Start Ollama with `OLLAMA_NO_CLOUD=1` for local-only inference. The adapter requires an HTTP loopback IP literal, such as `127.0.0.1`, and does not accept remote model tags ending in `:cloud` or `-cloud`. The machine operator controls the loopback daemon. Downloading model weights uses network access, and local inference may consume substantial memory and time. [Ollama local-only setup](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features)

## Configuration and credentials

TOML config contains the mode, provider, model, optional endpoint, limits, instruction directory, and the configured snapshot allowlist. Paths are relative to that config file. The trusted instruction directory must contain seven UTF-8 files named after the roles. The application ships [default instructions](../src/platform_core/instructions). Keys come directly from your process environment. The example environment file lists variable names and the program does not load it automatically.

| Cloud provider | Environment variable | Contract |
| --- | --- | --- |
| OpenAI | `OPENAI_API_KEY` | Chat Completions with JSON Schema and token usage |
| Anthropic | `ANTHROPIC_API_KEY` | Messages with `output_config.format` and token usage |
| Gemini | `GEMINI_API_KEY` | `generateContent` with JSON Schema and token usage |
| OpenAI-compatible | `OPENAI_COMPATIBLE_API_KEY` | Explicit trusted HTTPS API base URL, e.g. `https://example.invalid/v1`, that implements Chat Completions, JSON Schema, and usage counters |

For cloud mode, set `share_aggregates = true` only when you are permitted to send the selected aggregate metrics and trusted instructions to the configured provider. Built-in cloud vendors use fixed endpoints. The compatible endpoint receives its own key, distinct from the OpenAI key. Optional commercial calls use the user's provider account. Prices and billing are determined by that provider.

## Evidence and limits

The manager asks the model to classify the fixed weekly goal. The validated classification selects an application-owned plan. All seven deterministic roles still run. Once the existing reviewer approves the numbers, model calls under the Data, Sales, Finance, and Marketing roles select grounded observations. Reporting selects a lead, and the model-assisted Reviewer can withhold the entire advisory section. The report's fixed metrics, cited fields, and wording come from deterministic evidence or templates. The model cannot add text or numbers to the verified report, choose a file, or invoke tools.

Each request sends only the role's instructions and a projection of aggregate values or allowed decision labels. Dataset identifiers, file paths, raw rows, credentials, and user-supplied instructions in data do not enter the model prompt. The schema and code allowlist reject unsupported choices, injected commands, tool calls, incomplete responses, and missing usage. HTTP redirects and environment proxies are disabled.

The config bounds context reservations, output and cumulative tokens, individual calls, retries, and the overall run. The context preflight uses a conservative serialized-size estimate plus framing allowance. Provider usage is checked again on return. A failed attempt with unknown usage retains its reservation for the run. Actual framing and billing remain provider-dependent. An unavailable selected model yields an error rather than a provider switch. A reviewer decision to withhold returns the deterministic report with no advisory findings.

## MCP integration

The existing local stdio tools remain available. Client AI can call them while the server uses deterministic application code. To opt into internal model calls for `generate_business_report`, `analyze_sales`, `analyze_finance` or `analyze_marketing`, install both extras and replace the source flags in the server command with `--config /absolute/path/to/ai.toml`. A scoped analysis invokes only the selected specialist's model, exposes its raw choice and token usage, and independently verifies the published explanation. Review, demo, and Power BI computations remain deterministic. Adjust the client tool timeout above the configured total run deadline when using slow local models. [MCP guide](MCP.md)

## Verified locally

On Windows, Ollama 0.40.18 with `qwen2.5:0.5b` ran seven model calls per report against the synthetic example. Both CLI and the official MCP client over stdio returned the reviewed profit of 430000 halalas and verified advisory findings. The smoke run used cloud features disabled, a 40-second call timeout, and a 170-second run timeout. Cloud vendor contracts were tested with mock HTTP responses; live cloud accounts were outside this check.

## التشغيل بالعربية

الوضع الافتراضي حتمي. يشغّل ملف [الإعداد الأساسي](../examples/ai.toml) التقرير دون نموذج. لاستخدام نموذج محلي، ثبّت إضافة `ai` وشغّل Ollama مع `OLLAMA_NO_CLOUD=1`، ونزّل النموذج المحدد في [مثال Ollama](../examples/ai-ollama.toml). يشغّل السطر أدناه الوكلاء على لقطة اصطناعية.

```sh
uv run --no-sync multi-agent weekly --config examples/ai-ollama.toml --source example-weekly
```

في الوضع السحابي اختر المزود والنموذج صراحةً، وضع المفتاح في متغير البيئة المخصص، وفعّل `share_aggregates` فقط إذا كان مسموحًا إرسال المؤشرات المجمعة وتعليمات الوكلاء إلى المزود. لا تُحفظ المفاتيح في TOML. يمكن تعديل تعليمات الأدوار السبعة عن طريق `instructions_dir`. تظل الحسابات والأرقام والاستشهادات تحت تحقق الكود، ويقتصر اختيار النموذج على الملاحظات المدعومة. إخفاق المزود يوقف المسار المختار. يظل MCP الحتمي صالحًا عندما يتولى تطبيق العميل المحادثة واختيار الأدوات.

[OpenAI API](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) · [Anthropic structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) · [Gemini generateContent](https://ai.google.dev/api/generate-content) · [Ollama chat](https://docs.ollama.com/api/chat)

## Reviewed interpretation and routing

The model selects from closed labels. Finance receives the already reconciled
net result and may vote for profit, loss or break-even. The application checks
the vote against source arithmetic and supplies the verified interpretation
even if the model picked the wrong sign. The diagnostic raw vote remains visible.

Published advice distinguishes observations, conclusions and recommendations
and orders them by validated priority. Claims carry contributing metric values
and authorized physical source IDs. The independent reviewer rejects a changed
number, false sign, unsupported causal language, unscoped citation, or a
recommendation whose conditions do not hold. Cost ordering describes accounting
contributions. One weekly snapshot has no historical or attribution evidence.

The bilingual `ask` router uses explicit local phrases. Selected scope controls
the allowed workers. User wording stays local and is never sent to a provider
by this entry point. Arabic alef variants, diacritics, common Saudi colloquial
requests and polite prefixes are supported. Compound, negated and unauthorized
requests remain outside the supported vocabulary. Arabic aggregate prompt text
is transmitted as UTF-8 and the token preflight accounts for serialized bytes.
[Review and evaluation record](PHASE8-REVIEW.md)

يدعم الموجّه المحلي عبارات دارجة مثل «أبي تحليل المبيعات» و«أبغى أعرف الربح والخسارة». عند اختيار نموذج محلي، تستدعي التحليلات المنفردة الوكيل المختص وتعرض اختياره واستهلاكه إلى جانب تفسير يتحقق منه الكود. يبقى حساب Power BI والمراجعة المستقلة حتميين.
