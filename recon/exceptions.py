"""Run all reconciliation rules against the warehouse and store the results.

Reads the dbt staging layer, applies recon.rules, and writes two tables:
  recon.exceptions  one row per problem, with the source record behind it
  recon.summary     items checked, matched and excepted per check
"""

from __future__ import annotations

import duckdb
import pandas as pd

from recon import rules

GL_CASH_SQL = """
    select entry_id, entity_code, reference, min(posting_date) as posting_date,
           sum(debit - credit) as amount
    from staging.stg_gl
    where account_code = '1910'
    group by entry_id, entity_code, reference
"""
BANK_SQL = """
    select txn_id, entity_code, reference, booking_date, amount, counterparty
    from staging.stg_bank
"""
AP_SQL = """
    select entry_id, entity_code, reference, description, posting_date, sum(credit) as amount
    from staging.stg_gl
    where source = 'AP' and account_code = '2870'
    group by entry_id, entity_code, reference, description, posting_date
"""
PAYROLL_SQL = """
    select entity_code, period, cost_center_code, gross, employer_social
    from staging.stg_payroll
"""
GL_PAYROLL_SQL = """
    select entry_id, reference, entity_code, period, cost_center_code, account_code,
           sum(debit - credit) as amount
    from staging.stg_gl
    where source = 'PAYROLL' and account_code in ('5000', '5100')
    group by all
"""

EXCEPTION_COLUMNS = ["exception_id", "check_name", "exception_type", "entity_code", "period",
                     "reference", "amount", "difference", "record_table", "record_id",
                     "related_id", "detail", "status"]


def run_reconciliation(con: duckdb.DuckDBPyConnection) -> tuple[pd.DataFrame, pd.DataFrame]:
    gl_cash = con.sql(GL_CASH_SQL).df()
    bank = con.sql(BANK_SQL).df()
    ap = con.sql(AP_SQL).df()
    payroll = con.sql(PAYROLL_SQL).df()
    gl_payroll = con.sql(GL_PAYROLL_SQL).df()

    matches, bank_exc = rules.match_bank_to_gl(gl_cash, bank)
    dup_exc = rules.find_duplicate_invoices(ap)
    pay_exc = rules.reconcile_payroll(payroll, gl_payroll)

    exceptions = pd.DataFrame(bank_exc + dup_exc + pay_exc)
    if exceptions.empty:
        exceptions = pd.DataFrame(columns=EXCEPTION_COLUMNS)
    else:
        exceptions = exceptions.sort_values(["check_name", "period", "reference"])
        exceptions.insert(0, "exception_id",
                          [f"EXC-{i:04d}" for i in range(1, len(exceptions) + 1)])
        exceptions["status"] = "open"

    payroll_lines = len(gl_payroll)
    summary = pd.DataFrame([
        {"check_name": "bank_vs_gl", "items_checked": len(gl_cash) + len(bank),
         "items_matched": 2 * int((matches.match_rule == "exact").sum()) if len(matches) else 0},
        {"check_name": "duplicate_invoice", "items_checked": len(ap),
         "items_matched": len(ap) - len(dup_exc)},
        {"check_name": "payroll_vs_gl", "items_checked": payroll_lines,
         "items_matched": payroll_lines - len(pay_exc)},
    ])
    counts = exceptions.groupby("check_name").size()
    summary["exceptions"] = summary.check_name.map(counts).fillna(0).astype(int)
    summary["match_rate"] = (summary.items_matched / summary.items_checked).round(4)
    return exceptions[EXCEPTION_COLUMNS], summary


def write_results(con: duckdb.DuckDBPyConnection, exceptions: pd.DataFrame,
                  summary: pd.DataFrame) -> None:
    con.execute("CREATE SCHEMA IF NOT EXISTS recon")
    con.register("exceptions_df", exceptions)
    con.register("summary_df", summary)
    con.execute("CREATE OR REPLACE TABLE recon.exceptions AS SELECT * FROM exceptions_df")
    con.execute("CREATE OR REPLACE TABLE recon.summary AS SELECT * FROM summary_df")
