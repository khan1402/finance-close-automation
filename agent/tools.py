"""The four read-only tools the variance agent can call.

The agent never writes SQL. It can only call these functions, each of which runs
a fixed, parameterised query against the warehouse and returns rows that carry
source IDs (GL entry IDs, payroll run IDs, invoice IDs, customer IDs). The agent
must cite those IDs, and the validator checks that every cited ID and amount
really came back from a tool call.
"""

from __future__ import annotations

import json
from typing import Any

import duckdb

PRIOR_MONTHS = 3  # window for recent starters
TREND_MONTHS = 6  # months of history shown for each counterparty or customer


def _rows(con: duckdb.DuckDBPyConnection, sql: str, params: list) -> list[dict]:
    cur = con.execute(sql, params)
    cols = [c[0] for c in cur.description]
    out = []
    for row in cur.fetchall():
        rec = {}
        for col, val in zip(cols, row, strict=True):
            if hasattr(val, "is_finite"):  # Decimal
                val = float(val)
            elif isinstance(val, float):
                val = round(val, 2)
            elif hasattr(val, "isoformat"):
                val = val.isoformat()
            rec[col] = val
        out.append(rec)
    return out


# ---------------------------------------------------------------- tool 1


def get_variance_summary(con: duckdb.DuckDBPyConnection, period: str,
                         entity_code: str | None = None) -> dict:
    sql = """
        select 'BVA|' || v.period || '|' || v.entity_code || '|' || v.account_code || '|'
                   || v.cost_center_code                          as id,
               v.entity_code, v.account_code, a.account_name, a.pl_group,
               v.cost_center_code, c.cost_center_name,
               round(v.actual, 2) as actual, round(v.budget, 2) as budget,
               round(v.variance, 2) as variance, v.variance_pct, v.is_favourable
        from marts.fct_budget_vs_actual v
        join marts.dim_account a using (account_code)
        join marts.dim_cost_center c using (cost_center_code)
        where v.period = ? and (? is null or v.entity_code = ?) and abs(v.variance) >= 1
        order by abs(v.variance) desc
        limit 30
    """
    return {"period": period, "rows": _rows(con, sql, [period, entity_code, entity_code])}


# ---------------------------------------------------------------- tool 2


def _trend(rows: list[dict], key: str, period: str) -> list[dict]:
    """Turn (key, period, amount) rows into one row per key with a 6-month trend.

    baseline = average of the 3 oldest months in the window, so a change that
    started recently still shows up clearly against it.
    """
    by_key: dict[str, dict] = {}
    for r in rows:
        k = by_key.setdefault(r[key], {key: r[key], "trend": {}, "ids": []})
        k["trend"][r["period"]] = round(r["amount"], 2)
        if r["period"] == period:
            k["ids"] += r["ids"]
    out = []
    for k in by_key.values():
        months = sorted(k["trend"])
        if period not in k["trend"]:
            continue
        older = [k["trend"][m] for m in months if m < period][:3]
        baseline = round(sum(older) / len(older), 2) if older else 0.0
        current = k["trend"][period]
        out.append({key: k[key], "amount": current, "avg_first_3_months_of_trend": baseline,
                    "change_vs_first_3_months_avg": round(current - baseline, 2),
                    "trend_by_month": k["trend"], "ids": k["ids"][:10]})
    return sorted(out, key=lambda r: abs(r["change_vs_first_3_months_avg"]), reverse=True)


def get_gl_detail(con: duckdb.DuckDBPyConnection, account_code: str, period: str,
                  entity_code: str, cost_center_code: str | None = None) -> dict:
    sql = f"""
        select description as counterparty, period, sum(pl_amount) as amount,
               list(entry_id order by entry_id) as ids
        from marts.fct_gl_actuals
        where account_code = ? and entity_code = ? and (? is null or cost_center_code = ?)
          and period between strftime(cast(? || '-01' as date)
                                      - interval {TREND_MONTHS - 1} month, '%Y-%m') and ?
        group by all
    """
    raw = _rows(con, sql, [account_code, entity_code, cost_center_code, cost_center_code,
                           period, period])
    rows = _trend(raw, "counterparty", period)[:15]
    for r in rows:
        r["entry_ids"] = r.pop("ids")
    return {"account_code": account_code, "period": period, "entity_code": entity_code,
            "rows": rows}


# ---------------------------------------------------------------- tool 3


def get_payroll_detail(con: duckdb.DuckDBPyConnection, period: str, entity_code: str,
                       cost_center_code: str | None = None) -> dict:
    headcount_sql = """
        select 'PR-' || period || '-' || entity_code as run_id, cost_center_code,
               count(*) as headcount, round(sum(gross), 2) as gross,
               round(sum(employer_social), 2) as employer_social
        from staging.stg_payroll
        where entity_code = ? and (? is null or cost_center_code = ?)
          and period in (?, strftime(cast(? || '-01' as date) - interval 1 month, '%Y-%m'))
        group by all
        order by cost_center_code, run_id
    """
    starters_sql = f"""
        select e.employee_id, e.cost_center_code, round(e.monthly_salary, 2) as monthly_salary,
               round(p.employer_social, 2) as employer_social_this_month,
               e.start_month, e.planned_start_month,
               case when e.start_month < e.planned_start_month then 'earlier than plan'
                    when e.start_month > e.planned_start_month then 'later than plan'
                    else 'as planned' end as vs_plan
        from staging.stg_employees e
        left join staging.stg_payroll p
               on p.employee_id = e.employee_id and p.period = ?
        where e.entity_code = ? and (? is null or e.cost_center_code = ?)
          and e.start_month <= ?
          and e.start_month > strftime(cast(? || '-01' as date)
                                       - interval {PRIOR_MONTHS} month, '%Y-%m')
        order by e.start_month, e.employee_id
    """
    args = [entity_code, cost_center_code, cost_center_code, period, period]
    starters = _rows(con, starters_sql, [period, *args])
    summary: dict[str, dict] = {}
    for st in starters:  # totals by plan status, so the agent never has to add up salaries
        g = summary.setdefault(st["vs_plan"], {"vs_plan": st["vs_plan"], "employees": 0,
                                               "monthly_salary_total": 0.0,
                                               "employer_social_total": 0.0})
        g["employees"] += 1
        g["monthly_salary_total"] = round(g["monthly_salary_total"] + st["monthly_salary"], 2)
        g["employer_social_total"] = round(
            g["employer_social_total"] + (st["employer_social_this_month"] or 0), 2)
    return {
        "period": period, "entity_code": entity_code,
        "headcount_by_run": _rows(con, headcount_sql, args),
        f"starters_last_{PRIOR_MONTHS}_months": starters,
        "starters_summary": list(summary.values()),
    }


# ---------------------------------------------------------------- tool 4


def get_revenue_detail(con: duckdb.DuckDBPyConnection, period: str, entity_code: str) -> dict:
    customers_sql = """
        select customer_id, customer_name, invoice_id,
               round(actual_subscription, 2) as actual_subscription,
               round(planned_subscription, 2) as planned_subscription,
               round(subscription_variance, 2) as subscription_variance,
               round(actual_usage, 2) as actual_usage,
               round(planned_usage, 2) as planned_usage,
               round(usage_variance, 2) as usage_variance
        from marts.fct_revenue_by_customer
        where period = ? and entity_code = ?
          and (subscription_variance <> 0 or usage_variance <> 0)
        order by abs(subscription_variance + usage_variance) desc
    """
    trend_sql = f"""
        select customer_id, period, round(actual_usage, 2) as usage
        from marts.fct_revenue_by_customer
        where entity_code = ?
          and period between strftime(cast(? || '-01' as date)
                                      - interval {TREND_MONTHS - 1} month, '%Y-%m') and ?
        order by period
    """
    totals_sql = """
        select account_code, round(sum(variance), 2) as account_variance
        from marts.fct_budget_vs_actual
        where period = ? and entity_code = ? and account_code in ('3000', '3010')
        group by account_code
    """
    not_live_sql = """
        select customer_id, customer_name, round(subscription_fee, 2) as monthly_subscription_fee,
               planned_go_live_month, go_live_month
        from marts.dim_customer
        where entity_code = ? and planned_go_live_month <= ? and go_live_month > ?
    """
    rows = _rows(con, customers_sql, [period, entity_code])
    trends: dict[str, dict] = {}
    for t in _rows(con, trend_sql, [entity_code, period, period]):
        trends.setdefault(t["customer_id"], {})[t["period"]] = t["usage"]
    for r in rows:
        r["usage_trend_by_month"] = trends.get(r["customer_id"], {})

    account = {t["account_code"]: t["account_variance"]
               for t in _rows(con, totals_sql, [period, entity_code])}
    sub_total = round(sum(r["subscription_variance"] for r in rows), 2)
    usage_total = round(sum(r["usage_variance"] for r in rows), 2)
    reconciliation = {
        "subscription_3000": {
            "account_variance": account.get("3000", 0.0),
            "explained_by_customers": sub_total,
            "budget_rounding_difference": round(account.get("3000", 0.0) - sub_total, 2)},
        "usage_3010": {
            "account_variance": account.get("3010", 0.0),
            "explained_by_customers": usage_total,
            "budget_rounding_difference": round(account.get("3010", 0.0) - usage_total, 2)},
    }
    return {
        "period": period, "entity_code": entity_code,
        "customer_variances_vs_plan": rows[:10],
        "customer_totals_vs_account_variance": reconciliation,
        "planned_but_not_live": _rows(con, not_live_sql, [entity_code, period, period]),
    }


# ---------------------------------------------------------------- registry

TOOLS = {
    "get_variance_summary": get_variance_summary,
    "get_gl_detail": get_gl_detail,
    "get_payroll_detail": get_payroll_detail,
    "get_revenue_detail": get_revenue_detail,
}

_PERIOD = {"type": "string", "description": "Month in YYYY-MM format, e.g. 2026-11"}
_ENTITY = {"type": "string", "enum": ["FI01", "EE01"], "description": "Legal entity code"}
_PERIOD_ENTITY = {"period": _PERIOD, "entity_code": _ENTITY}

TOOL_SPECS = [
    {
        "name": "get_variance_summary",
        "description": "Budget vs actual by account and cost center for one month, largest "
                       "variances first. Revenue and expenses are both positive numbers.",
        "input_schema": {"type": "object", "properties": _PERIOD_ENTITY, "required": ["period"]},
    },
    {
        "name": "get_gl_detail",
        "description": "GL actuals for one account in one month, grouped by counterparty "
                       "(vendor or journal), with a 6-month trend, the change vs the average of "
                       "the first 3 months of that trend, and the entry IDs.",
        "input_schema": {
            "type": "object",
            "properties": {"account_code": {"type": "string"}, "period": _PERIOD,
                           "entity_code": _ENTITY, "cost_center_code": {"type": "string"}},
            "required": ["account_code", "period", "entity_code"],
        },
    },
    {
        "name": "get_payroll_detail",
        "description": "Payroll headcount and cost for this and the previous month, plus "
                       "employees who started in the last 3 months and whether that was "
                       "earlier or later than planned.",
        "input_schema": {
            "type": "object",
            "properties": {"period": _PERIOD, "entity_code": _ENTITY,
                           "cost_center_code": {"type": "string"}},
            "required": ["period", "entity_code"],
        },
    },
    {
        "name": "get_revenue_detail",
        "description": "Revenue actual vs plan per customer (subscription and usage) with a "
                       "6-month usage trend, how much of the account variance the customers "
                       "explain, and customers planned to be live who have not gone live.",
        "input_schema": {"type": "object", "properties": _PERIOD_ENTITY,
                         "required": ["period", "entity_code"]},
    },
]


class ToolRunner:
    """Executes tool calls and remembers every ID and number they returned."""

    def __init__(self, con: duckdb.DuckDBPyConnection) -> None:
        self.con = con
        self.seen_ids: set[str] = set()
        self.seen_numbers: set[float] = set()
        self.calls: list[dict] = []

    def run(self, name: str, args: dict[str, Any]) -> str:
        if name not in TOOLS:
            return json.dumps({"error": f"Unknown tool {name}"})
        try:
            result = TOOLS[name](self.con, **args)
        except Exception as exc:  # the agent sees the error and can retry
            result = {"error": f"{type(exc).__name__}: {exc}"}
        self._collect(result)
        self.calls.append({"tool": name, "args": args})
        return json.dumps(result, default=str)

    def _collect(self, value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                self._collect(v, k)
        elif isinstance(value, list):
            for v in value:
                self._collect(v, key)
        elif isinstance(value, bool):
            return
        elif isinstance(value, int | float):
            self.seen_numbers.add(round(float(value), 2))
        elif isinstance(value, str) and (key in {"id", "run_id", "invoice_id", "employee_id",
                                                 "customer_id", "entry_ids", "invoice_ids"}):
            self.seen_ids.add(value)
