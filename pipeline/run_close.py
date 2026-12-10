"""Run the whole month-end close with one command.

    ingest -> dbt build -> reconciliation -> variance agent -> review queue
    -> Parquet export for Power BI

The agent step uses cached explanations by default, so the close (and the
public demo) runs without an API key. Use --live to call Claude for any
variance that has no cached explanation yet.

Run:  python -m pipeline.run_close [--live] [--reset-reviews]
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time

import duckdb

from pipeline.ingest import ingest
from pipeline.paths import DBT_DIR, WAREHOUSE, dbt_command

CLOSE_PERIOD = "2026-11"


def _step(name: str) -> float:
    print(f"-> {name}", flush=True)
    return time.perf_counter()


def run_agent(con: duckdb.DuckDBPyConnection, live: bool) -> tuple[int, int]:
    from agent.variance_agent import (
        explain_variance,
        load_cached,
        material_variances,
        save_cache,
        store_outputs,
    )

    results, missing = [], 0
    for line in material_variances(con, CLOSE_PERIOD):
        result = load_cached(line["variance_id"])
        if result is None and live:
            result = explain_variance(con, line)
            save_cache(result)
        if result is None:
            missing += 1
            print(f"   {line['variance_id']:<30} no cached explanation (use --live)")
            continue
        fixed = " after 1 repair" if result.get("repair_attempts") else ""
        print(f"   {line['variance_id']:<30} {result['validation_status']}{fixed}")
        for issue in result["validation_issues"]:
            print(f"      ! {issue}")
        results.append(result)
    store_outputs(con, results)
    return len(results), missing


def run_close(live: bool = False, reset_reviews: bool = False, quiet: bool = False) -> None:
    from controls.approval import build_review_queue
    from recon.exceptions import run_reconciliation, write_results

    start = time.perf_counter()
    _step("Load raw data into the warehouse")
    ingest()

    _step("Build and test the star schema (dbt)")
    cmd = [*dbt_command(), "build", "--profiles-dir", "."] + (["--quiet"] if quiet else [])
    subprocess.run(cmd, cwd=DBT_DIR, check=True, stdout=sys.stdout if not quiet else None)

    with duckdb.connect(str(WAREHOUSE)) as con:
        if reset_reviews:
            con.execute("DROP SCHEMA IF EXISTS controls CASCADE")
        _step("Reconcile bank, invoices and payroll")
        exceptions, _ = run_reconciliation(con)
        write_results(con, exceptions, _)

        _step("Explain material variances")
        done, missing = run_agent(con, live)

        _step("Build the review queue")
        added = build_review_queue(con)

    _step("Export reporting tables for Power BI")
    from pipeline.export_parquet import export

    export(quiet=True)

    print(f"Close complete in {time.perf_counter() - start:.1f}s: {len(exceptions)} exceptions, "
          f"{done} explanations ({missing} without cache), "
          f"{sum(added.values())} new items in the review queue")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the month-end close.")
    parser.add_argument("--live", action="store_true", help="call Claude for uncached variances")
    parser.add_argument("--reset-reviews", action="store_true",
                        help="clear all approvals and the audit trail, then rebuild the queue")
    args = parser.parse_args()
    run_close(live=args.live, reset_reviews=args.reset_reviews)


if __name__ == "__main__":
    main()
