# DAX measures

All measures live in one table called `_Measures` (Home > Enter data > name it `_Measures` > Load, then delete its empty column once the first measure is added).
Amounts are EUR. Costs have a natural positive sign, so for costs a positive variance means overspend.

## P&L

```dax
Actual = SUM ( fct_budget_vs_actual[actual] )

Budget = SUM ( fct_budget_vs_actual[budget] )

Variance = [Actual] - [Budget]

Variance % = DIVIDE ( [Variance], ABS ( [Budget] ) )

-- Positive = good for the company, for revenue and costs alike.
-- Used for colouring and for "favourable / unfavourable" labels.
Variance (fav +) =
SUMX (
    VALUES ( dim_account[account_type] ),
    IF ( dim_account[account_type] = "revenue", [Variance], - [Variance] )
)

Revenue = CALCULATE ( [Actual], dim_account[pl_group] = "Revenue" )

Revenue budget = CALCULATE ( [Budget], dim_account[pl_group] = "Revenue" )

Costs = CALCULATE ( [Actual], dim_account[statement] = "PL", dim_account[account_type] = "expense" )

Costs budget = CALCULATE ( [Budget], dim_account[statement] = "PL", dim_account[account_type] = "expense" )

Operating result = [Revenue] - [Costs]

Operating result budget = [Revenue budget] - [Costs budget]

Operating result variance = [Operating result] - [Operating result budget]

Operating margin % = DIVIDE ( [Operating result], [Revenue] )

-- Conditional-formatting colour: green when favourable, red when not.
Variance colour = IF ( [Variance (fav +)] >= 0, "#2E8B57", "#C0392B" )
```

## Headcount and personnel cost

Headcount is a month-end stock, so it must not be summed across months.
These measures take the latest month in the current filter.

```dax
Latest period = MAX ( dim_date[period] )

Headcount =
VAR m = [Latest period]
RETURN CALCULATE ( SUM ( fct_headcount[actual_headcount] ), dim_date[period] = m )

Planned headcount =
VAR m = [Latest period]
RETURN CALCULATE ( SUM ( fct_headcount[planned_headcount] ), dim_date[period] = m )

Headcount vs plan = [Headcount] - [Planned headcount]

Starters = SUM ( fct_headcount[starters] )

Early starters = SUM ( fct_headcount[early_starters] )

Personnel cost = SUM ( fct_headcount[salary_cost] ) + SUM ( fct_headcount[employer_social_cost] )

Personnel cost budget =
SUM ( fct_headcount[budget_salary_cost] ) + SUM ( fct_headcount[budget_employer_social_cost] )

Personnel cost variance = [Personnel cost] - [Personnel cost budget]

Cost per head (month) =
VAR m = [Latest period]
RETURN DIVIDE ( CALCULATE ( [Personnel cost], dim_date[period] = m ), [Headcount] )
```

## Close health

```dax
Bank match rate =
CALCULATE ( MAX ( close_recon_summary[match_rate] ), close_recon_summary[check_name] = "bank_vs_gl" )

Exceptions found = COUNTROWS ( close_exceptions )

Open exceptions = CALCULATE ( COUNTROWS ( close_exceptions ), close_exceptions[review_status] = "pending_review" )

Exceptions resolved = [Exceptions found] - [Open exceptions]

Explanations validated =
CALCULATE ( COUNTROWS ( close_explanations ), close_explanations[validation_status] = "validated" )

Explanations approved =
CALCULATE ( COUNTROWS ( close_explanations ), close_explanations[review_status] = "approved" )

Journals posted = DISTINCTCOUNT ( close_posted_journals[item_id] )

Journals proposed = CALCULATE ( COUNTROWS ( close_exceptions ), close_exceptions[has_journal] = TRUE () )

Posted debits = SUM ( close_posted_journals[debit] )

Posted credits = SUM ( close_posted_journals[credit] )

Posted journals balance = IF ( ROUND ( [Posted debits] - [Posted credits], 2 ) = 0, "Yes", "No" )
```

## Format strings

| Measure | Format |
|---|---|
| Actual, Budget, Variance, Revenue, Costs, Operating result, Personnel cost… | `#,0;-#,0;0` |
| Variance %, Operating margin %, Bank match rate | `0.0%` (stored as fractions, e.g. 0.9898) |
| Headcount measures, counts | `#,0` |
