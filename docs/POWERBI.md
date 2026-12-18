# Local Power BI agent

The optional Power BI agent validates a local relational dataset, builds a star schema, computes reconciliation and statistics, and writes an editable PBIP project with a PBIR report and TMDL semantic model. It uses Python's standard library. The existing weekly agents, CLI, and MCP tools retain their original scope.

## Quick start

From a checkout with the base package installed, create an empty output directory called `bi-output`, then run:

```console
multi-agent bi demo-data bi-data
multi-agent bi inspect --data bi-data
multi-agent bi project --data bi-data --output bi-output --language en
multi-agent bi project --data bi-data --output bi-output --language ar
multi-agent bi dax --data bi-data
multi-agent bi trends --data bi-data
multi-agent bi forecast --data bi-data --months 3
```

Each project receipt includes the relative directory, project ID, and entry point. Extract or move the entire project directory together. In a compatible Power BI Desktop build, open `BusinessIntelligence.pbip`, refresh the model, then inspect the seven pages. In DAX Query View, run `Reconcile.dax` and `Monthly.dax` from the semantic model. Compare the outputs to `analysis-evidence.json`, which records currency amounts in minor units. Format and interaction compatibility depends on the Desktop release.

Run `multi-agent bi review --data bi-data --output bi-output --language ar --project-id <id>` to compare a generated project against its authorized inputs. A saved Desktop edit changes the generated baseline and will be flagged by this check. The reviewer has no expression execution capability. Both English and Arabic reports use the same dimension fields and measures. The Arabic pages translate labels and mirror the layout. [Native Desktop verification](AGENT-QUALITY.md) covers both languages. Interactive drill-through is outside v0.1.0 support, since the Product binding is declared on the sales page and the report has no separate product-detail navigation flow.

## Model and data contract

Input directories are operator-owned. The CSV files in the following table use the headers in the source contract, UTF-8, ISO dates, and unsigned integer SAR halalas for money. Rows are imported as typed values. Dimensional IDs require an exact match. Absent optional fact tables suppress the measures that depend on them. Missing required cells, malformed values, duplicate keys and invalid relationships reject the dataset without alteration.

| CSV | Grain and role |
| --- | --- |
| `Sales.csv` | One sales row per order, one product per order. Gross, discount and refund are separate. Contains COGS. |
| `Product.csv`, `Customer.csv`, `Branch.csv` | Unique product, customer and branch dimensions. |
| `Expense.csv`, `Budget.csv` | Daily operating cost or revenue budget per branch. |
| `Campaign.csv`, `Marketing.csv` | Unique campaign and daily campaign spend, attributed revenue and attributed acquisitions. |

Single-direction one-to-many filters flow from Calendar, Product, Customer, Branch and Campaign into the four fact tables. Calendar covers whole years around the source range. The what-if parameter and the generated forecast are disconnected. Campaign attribution is kept separate from recognized sales revenue. Product profitability measures gross profit after COGS. Branch, product, customer and campaign slices do not allocate total company costs or net profit. Finance and budget comparisons require complete date-by-dimension coverage for the days in the Sales file. Time intelligence and forecasting require contiguous observed sales days and complete boundary months.

Measures include net sales revenue, total and gross costs and profits when sources support them, margin, three period-to-date measures, month/year comparisons, variance to budget, monthly repeat-purchaser retention, AOV, ROAS and cost per reported acquisition, running revenue, a three-month average, top-five product revenue and scenario revenue. Zero or absent denominators produce blanks. The product detail page declares a drill-through binding. Pages use native cards, slicers, charts and tables.

## Analysis and validation boundaries

The analysis evidence includes least-squares monthly slope, weekday median absolute deviation outliers, product ABC and Pareto concentration, customer segmentation at empirical frequency and value medians, product gross contribution, campaign metrics, budget variance and revenue scenarios. A scenario is a proportional adjustment to recorded revenue. It does not project prices or expenses. The seasonal naïve forecast needs 24 complete months. It reports a 12-month holdout MAE and an empirical residual range anchored to the point estimate. This interval has no guaranteed coverage. Neither analytics nor DAX implies causation or incremental marketing impact.

The agent reconciles core accounting amounts in independent Python and SQL aggregations. On a complete common week it also invokes the prior seven-agent workflow and checks the accepted profit. DAX validation accepts exact expressions from the generated catalog. Power BI execution of those expressions is a separate check. Generated Power Query M imports normalized embedded snapshots using CSV and GZip. It has no connections, credentials or user-authored expressions. To refresh from changed input records, regenerate the PBIP from the newly approved CSV files. Power BI refresh reimports the embedded snapshot.

For approved metrics, supply `SalesControl.csv` with `Date,ExpectedOrders`.
Use an independent export or other authoritative count for each day. Include
explicit zero counts for days with no orders. A missing count means unknown
coverage. Counts detect missing or excess rows and can miss a substituted order
with a matching count. Sales order IDs must also be unique.

Each receipt identifies the requested week, defined as the latest observed or
declared period closed on Sunday, and reports its missing or mismatched source
keys. The alternative week and skipped period list are explicit. Weekly approval
requires all seven sales controls plus one expense per branch and one spend row
per campaign per day. Missing budget rows suppress budget metrics separately.
Trends and forecasts require confirmed sales coverage. [Financial review record](POWERBI-AUDIT-FIX.md)

## MCP and security

Start local stdio with `--powerbi-data <dir> --powerbi-output <existing-private-dir>`. The usual source and report settings can be supplied alongside these flags. The seven new tools are `inspect_data_model`, `generate_powerbi_project`, `generate_dax_measures`, `validate_dax_measures`, `analyze_business_trends`, `forecast_business_performance` and `review_powerbi_project`. Supplying both flags enables the BI agent and its tools. Paths and UUID assignment remain under operator control. Use private directories with a single trusted OS owner. Projects carry embedded data, so treat them as sensitive when using data other than the synthetic example. MCP project receipts are local to the running session.

The reader imposes per-file and aggregate byte and row limits, constrains CSV paths, and rejects symlinks and duplicate JSON fields at the protocol and snapshot boundaries. Exports are staged, read back and compared before publication to the configured folder. Review checks generated text and model data without launching Desktop or evaluating user expressions. The implementation has no cloud or Codex runtime dependencies.

## Verification

See [the Arabic review record](POWERBI.ar.md) and the evidence in the independent review package. An optional verifier in `tests/validate_powerbi_schemas.py` checks the PBIP/PBIR JSON against the Microsoft schemas. Use it with the MCP extra for `jsonschema`, a schema cache, and `--online` only to fetch Microsoft schema documents. Product runtime is offline.

Official references: [PBIP](https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-overview), [PBIR](https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-report), [TMDL](https://learn.microsoft.com/en-us/analysis-services/tmdl/tmdl-overview), [Power BI JSON schemas](https://github.com/microsoft/json-schemas/tree/main/fabric), [DAX Query View](https://learn.microsoft.com/en-us/power-bi/transform-model/dax-query-view), [Report themes](https://learn.microsoft.com/en-us/power-bi/create-reports/report-themes-create-custom).
