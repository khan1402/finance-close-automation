"""Export the reporting tables to Parquet for Power BI.

Power BI reads these files instead of connecting to DuckDB, so the report needs
no database driver. Each Parquet file is one table of the star schema or one
control table from the close run. The same tables are also written as sheets of
one Excel workbook (finance_close.xlsx), so Power BI can load all of them in one
step: Get data > Excel workbook > tick every sheet > Load.

Run after the close:  python -m pipeline.export_parquet
"""

from __future__ import annotations

import argparse

import duckdb
import pandas as pd

from pipeline.paths import EXPORT_DIR, WAREHOUSE

WORKBOOK = EXPORT_DIR / "finance_close.xlsx"

# Power BI table name -> SQL. Dimensions first, then facts, then close controls.
EXPORTS: dict[str, str] = {
    "dim_date": "SELECT * FROM marts.dim_date",
    "dim_entity": "SELECT * FROM marts.dim_entity",
    "dim_account": "SELECT * FROM marts.dim_account",
    "dim_cost_center": "SELECT * FROM marts.dim_cost_center",
    "dim_customer": "SELECT * FROM marts.dim_customer",
    "fct_gl_actuals": "SELECT * FROM marts.fct_gl_actuals",
    "fct_budget_vs_actual": "SELECT * FROM marts.fct_budget_vs_actual",
    "fct_revenue_by_customer": "SELECT * FROM marts.fct_revenue_by_customer",
    "fct_headcount": "SELECT * FROM marts.fct_headcount",
    "close_exceptions": """
        SELECT e.exception_id, e.check_name, e.exception_type, e.entity_code, e.period,
               e.reference, e.amount, e.difference, e.record_id, e.related_id, e.detail,
               coalesce(r.status, 'pending_review') AS review_status,
               r.proposed_action, r.has_journal, r.decided_by, r.decision_reason
        FROM recon.exceptions AS e
        LEFT JOIN controls.review_items AS r ON r.source_id = e.exception_id""",
    "close_recon_summary": "SELECT * FROM recon.summary",
    "close_explanations": """
        SELECT o.output_id, o.period, o.entity_code, o.account_code, o.cost_center_code,
               o.actual, o.budget, o.variance, o.summary AS ai_summary,
               coalesce(r.summary, o.summary) AS reviewed_summary,
               o.nature, o.confidence, o.validation_status, o.suggested_action, o.model,
               o.prompt_version, coalesce(r.status, o.review_status) AS review_status,
               r.decided_by
        FROM agent.outputs AS o
        LEFT JOIN controls.review_items AS r ON r.item_id = o.output_id""",
    "close_posted_journals": "SELECT * FROM controls.posted_journals",
    "close_audit_log": """
        SELECT event_id, event_time, item_id, item_type, action, from_status, to_status,
               actor, reason
        FROM controls.audit_log""",
}


def export(con: duckdb.DuckDBPyConnection | None = None, quiet: bool = False) -> dict[str, int]:
    """Write every table in EXPORTS to data/exports/<name>.parquet. Returns row counts."""
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    own = con is None
    if own:
        con = duckdb.connect(str(WAREHOUSE), read_only=True)
    counts: dict[str, int] = {}
    sheets: dict[str, pd.DataFrame] = {}
    try:
        for name, sql in EXPORTS.items():
            path = EXPORT_DIR / f"{name}.parquet"
            con.execute(f"COPY ({sql}) TO '{path.as_posix()}' (FORMAT parquet)").fetchall()
            df = con.execute(sql).df()
            counts[name] = len(df)
            sheets[name] = df
            if not quiet:
                print(f"  {name:<26} {counts[name]:>6,} rows")
    finally:
        if own:
            con.close()
    _write_workbook(sheets)
    if not quiet:
        print(f"Exported {len(counts)} tables to {EXPORT_DIR} (Parquet + {WORKBOOK.name})")
    return counts


def _write_workbook(sheets: dict[str, pd.DataFrame]) -> None:
    """One sheet per table. Decimals become floats so Excel stores them as numbers."""
    with pd.ExcelWriter(WORKBOOK, engine="openpyxl") as writer:
        for name, df in sheets.items():
            df = df.copy()
            for col in df.columns:
                if df[col].dtype == object and df[col].map(type).astype(str).str.contains(
                        "Decimal").any():
                    df[col] = df[col].astype(float)
            df.to_excel(writer, sheet_name=name, index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args()
    export()
