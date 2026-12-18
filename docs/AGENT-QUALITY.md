# Agent quality verification | 18 December 2026

## Local model evaluation

The installed models were evaluated using the unchanged three financial cases and twelve bilingual intent probes from `tests/run_local_model_audit.py`. No additional models were downloaded. The actual model choice is distinct from the allowed application routing and evidence-checked conclusions.

| Measure | Prior Qwen 0.5B | Improved Qwen 0.5B | SmolLM2 135M |
| --- | ---: | ---: | ---: |
| Raw financial classification | 3/3 | 3/3 | 2/3 |
| Raw marketing recommendation | 2/3 | 3/3 | 0/3 |
| Raw English intent | 3/6 | 3/6 | 1/6 |
| Raw Arabic intent | 1/6 | 4/6 | 1/6 |
| Restricted application router | 12/12 | 12/12 | 12/12 |
| Report advisory releases | Unknown | 3/3 | 3/3 |
| Loaded model allocation (bytes) | Unavailable | 486067403 | 204052888 |

Qwen is the preferred installed model on these synthetic probes. The allocation is the value reported by Ollama, excluding the rest of the operating system and peak process memory. The scores are small-sample observations. No broad benchmark or unrestricted Arabic language understanding is established.

The native UTF-8 prompt fix avoids presenting literal Unicode escapes to the model. The expanded local route vocabulary includes common Saudi colloquial requests, with regression checks for negated and compound requests. Scoped sales, finance and marketing now emit a source-checked explanation, and optionally call their respective model and report usage. Actual Qwen scoped calls returned `order_volume`, `negative_profit` and `audit_tracking` on a synthetic loss case with five orders and zero conversions. The deterministic verification accepted all three. Report generation retains its seven model choices and independent checks. The eighth agent, Power BI, generates calculations and models deterministically.

## Power BI Desktop 2.160.1151.0

Opened and refreshed the final Arabic and English PBIP projects on Windows using their synthetic 108,212-order snapshots. Each model passed 46 independent numeric comparisons, including 26 measures and 24 monthly observations. Native Desktop exported seven pages per language to PDF. Both corrected charts were visible with separate revenue/gross-profit series and customers counted separately from order value.

The Arabic customer page's retention card requires a single month with a previous month. February 2024 showed 99.8% and 599 active customers on an interactive filter selection. The English executive page's East region filter displayed approximately SAR 11.27M revenue and 54K orders, with company-wide net profit and margin blank by design. Clearing the filter restored SAR 22.52M revenue and SAR 4.25M net profit. The fourteen exported pages were inspected visually. The report remains a functional dashboard with small chart and card labels, and the unselected monthly retention KPI displays a native blank. Interactive drill-through and live Desktop refresh of corrupted fixtures are still unverified.

## Regression

Windows Python 3.12 passed 207 tests. The official MCP client discovered and invoked all 23 tools via stdio. An initial focused run found that the old retry-budget fixture was too small for the expanded instruction text. The fixture now permits the first reservation and rejects the second, preserving its original assertion. Ruff, strict Mypy and source Gitleaks pass. No cloud inference, database customer data, public publication or license adoption was used in this round.

## الملخص بالعربية

ارتفعت نتيجة فهم العربية في النموذج المحلي Qwen من حالة واحدة إلى أربع حالات من ست في مجموعة التقييم نفسها. ظلّت الحسابات والمراجعة مستقلة عن النموذج، وأضيفت التحليلات المنفردة المدعومة بالنموذج مع إثباتات المصدر. نجح تحديث مشروعي Power BI وفحص التقريرين بصريًا ومطابقة 92 نتيجة DAX مع الحسابات المرجعية. يبقى النموذج الصغير محدودًا في فهم اللغة المفتوحة، وتظل خاصية Drill-through خارج التحقق المعتمد.
