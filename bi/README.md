# Power BI report

A 4-page CFO report on the same star schema the close pipeline builds.
Power BI reads Parquet files exported by `python -m pipeline.export_parquet`
(the close runs it automatically), so no database driver is needed.

| File | What it is |
|---|---|
| `finance_close.pbix` | The report |
| `measures.tmdl` | All measures with number formats (paste into TMDL view, Apply) |
| `dax_measures.md` | The same measures, explained |
| `theme.json` | Colours and fonts matching the Streamlit app |
| `power_query.m` | Optional loader for the Parquet files instead of Excel |
| `screenshots/` | One PNG per page |

## 1. Load the data

1. Run the close in WSL: `python -m pipeline.run_close`. It writes `data/exports/finance_close.xlsx`
   (one sheet per table) plus the same tables as Parquet.
2. Copy `finance_close.xlsx` to a Windows folder (Power BI cannot always read `\\wsl$` paths).
3. Power BI Desktop > Import data from Excel > tick all 14 sheets > Load.
4. In Power Query, use "Use first row as headers" on `dim_entity` and `dim_cost_center` (all-text sheets).
5. Set these columns to type Date: `dim_date[date_day]`, `period_start_date` in `fct_budget_vs_actual`,
   `fct_headcount` and `fct_revenue_by_customer`, and `fct_gl_actuals[posting_date]`.

## 2. Model

Model view. Delete any relationships Power BI guessed, then create these (all single direction, many-to-one):

| From (many) | To (one) |
|---|---|
| `fct_budget_vs_actual[period_start_date]` | `dim_date[date_day]` |
| `fct_headcount[period_start_date]` | `dim_date[date_day]` |
| `fct_revenue_by_customer[period_start_date]` | `dim_date[date_day]` |
| `fct_gl_actuals[posting_date]` | `dim_date[date_day]` |
| `fct_budget_vs_actual[entity_code]`, `fct_headcount[entity_code]`, `fct_gl_actuals[entity_code]` | `dim_entity[entity_code]` |
| `fct_budget_vs_actual[account_code]`, `fct_gl_actuals[account_code]` | `dim_account[account_code]` |
| `fct_budget_vs_actual[cost_center_code]`, `fct_headcount[cost_center_code]`, `fct_gl_actuals[cost_center_code]` | `dim_cost_center[cost_center_code]` |
| `fct_revenue_by_customer[customer_id]` | `dim_customer[customer_id]` |

The `close_*` tables stay unrelated: they describe the November close, not a time series.

Then:
- Mark `dim_date` as the date table (Table tools > Mark as date table > `date_day`).
- Select `dim_account[pl_group]` > Column tools > Sort by column > `pl_sort`, so P&L lines appear in statement order.
- Hide the key columns on the fact tables (right-click > Hide in report view).
- View > Themes > Browse for themes > `theme.json`.
- Create an empty `_Measures` table (Enter data), then paste `measures.tmdl` into TMDL view and Apply.

## 3. Pages

Canvas 1280 × 720. Every page: title top-left (text box, Segoe UI Semibold 20), a period slicer top-right (`dim_date[period]`, single select, dropdown, default 2026-11), and an entity slicer next to it (`dim_entity[entity_name]`).

### Page 1 · Executive summary
- 4 cards: Revenue, Costs, Operating result, Operating margin %. Each with a reference label showing the variance vs budget.
- Line chart: `dim_date[period]` on the x-axis; Revenue, Revenue budget, Costs, Costs budget. **Ignores the period slicer** (Format > Edit interactions > None), so it always shows 12 months.
- Clustered bar: `dim_account[account_name]` by Variance, top 8 by absolute variance. Bars coloured by the `Variance colour` measure (Format > Bars > fx > Field value).
- Text box: "November close: revenue 44,812 under budget, costs 83,871 over. Main drivers: GPU compute (+62,755) and 4 engineers hired early (personnel +30,543)."

### Page 2 · P&L variance
- Matrix: rows `dim_account[pl_group]` > `dim_entity[entity_name]` > `dim_cost_center[cost_center_name]` > `dim_account[account_name]`; values Actual, Budget, Variance, Variance %. Variance with font colour from `Variance colour`. Drill down with +/− icons.
- Waterfall: category `dim_account[pl_group]`, value `Variance (fav +)`. Shows how budget result becomes actual result.
- Decomposition tree (optional): analyse `Variance`, explain by entity, cost center, account.

### Page 3 · Headcount and cost
- Cards: Headcount, Planned headcount, Headcount vs plan, Cost per head (month).
- Line and clustered column chart: x `dim_date[period]`; columns Starters; lines Headcount and Planned headcount. Ignores the period slicer. The October gap is the 4 early hires.
- Clustered bar: `dim_cost_center[cost_center_name]` by Personnel cost variance.
- Table: period, cost center, Starters, Early starters, Personnel cost, Personnel cost budget.

### Page 4 · Close health
- Cards: Bank match rate, Open exceptions, Explanations approved, Journals posted, Posted journals balance.
- Donut: `close_exceptions[exception_type]` by Exceptions found.
- Stacked bar: `close_exceptions[exception_type]` by count, legend `review_status`.
- Table: `close_explanations` account_code, cost_center_code, variance, nature, validation_status, review_status, reviewed_summary (word wrap on).
- Footer text: "Figures are produced by code; Claude explains the variances and every figure it cites is checked against the source data before a person approves it."

## 4. Refresh after a review session

Approvals in the Streamlit app change the `close_*` tables. To show them in Power BI:
`python -m pipeline.export_parquet` in WSL, copy `finance_close.xlsx` over the Windows copy, then **Refresh** in Power BI.
