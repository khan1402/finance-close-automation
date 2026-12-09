"""The Power BI export writes every table, and the files agree with the warehouse."""

from __future__ import annotations

import duckdb
import pandas as pd

from controls.approval import build_review_queue
from pipeline.export_parquet import EXPORTS, WORKBOOK, export
from pipeline.paths import EXPORT_DIR
from pipeline.run_close import run_agent
from recon.exceptions import run_reconciliation, write_results


def test_export_writes_every_table_with_matching_totals(warehouse):
    # Own cursor, so this test's writes leave no open results on the shared connection.
    cur = warehouse.cursor()
    exceptions, summary = run_reconciliation(cur)
    write_results(cur, exceptions, summary)
    run_agent(cur, live=False)
    build_review_queue(cur)
    counts = export(cur, quiet=True)
    assert set(counts) == set(EXPORTS)
    for name in EXPORTS:
        assert (EXPORT_DIR / f"{name}.parquet").exists()
    con = duckdb.connect()
    path = (EXPORT_DIR / "fct_budget_vs_actual.parquet").as_posix()
    rows, variance = con.execute(
        f"SELECT count(*), round(sum(variance), 2) FROM '{path}'").fetchone()
    assert rows == counts["fct_budget_vs_actual"] > 0
    expected = cur.execute(
        "SELECT round(sum(variance), 2) FROM marts.fct_budget_vs_actual").fetchone()[0]
    assert variance == expected
    assert counts["close_exceptions"] == 25
    assert counts["close_explanations"] == 5
    sheets = pd.read_excel(WORKBOOK, sheet_name=None)
    assert set(sheets) == set(EXPORTS)
    assert round(sheets["fct_budget_vs_actual"].variance.sum(), 2) == float(expected)
    cur.close()
