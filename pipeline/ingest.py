"""Load the raw CSV files into the DuckDB warehouse.

Every file becomes a table in the `raw` schema. Columns are loaded as text on
purpose: typing and cleaning happen in the dbt staging models, so the raw layer
is an exact copy of what the source systems delivered.

Run:  python -m pipeline.ingest
"""

from __future__ import annotations

import duckdb

from pipeline.paths import RAW_DIR, WAREHOUSE

ANSWER_KEY = "errors_manifest"


def ingest() -> dict[str, int]:
    # The answer key is for tests only: it never enters the warehouse, so neither the
    # recon engine nor the agent can see it.
    files = sorted(p for p in RAW_DIR.glob("*.csv") if p.stem != ANSWER_KEY)
    if not files:
        raise FileNotFoundError(f"No CSV files in {RAW_DIR}. Run scripts/generate_synthetic.py")

    WAREHOUSE.parent.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    with duckdb.connect(str(WAREHOUSE)) as con:
        con.execute("CREATE SCHEMA IF NOT EXISTS raw")
        for path in files:
            table = path.stem
            con.execute(
                f"CREATE OR REPLACE TABLE raw.{table} AS "
                "SELECT * FROM read_csv(?, header = true, all_varchar = true)",
                [str(path)],
            )
            counts[table] = con.execute(f"SELECT count(*) FROM raw.{table}").fetchone()[0]
    return counts


def main() -> None:
    counts = ingest()
    print(f"Loaded {len(counts)} tables into {WAREHOUSE.name} (schema raw):")
    for table, n in counts.items():
        print(f"  raw.{table:<20}{n:>7,}")


if __name__ == "__main__":
    main()
