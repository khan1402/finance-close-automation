"""Run the month-end reconciliation.

Run:  python -m recon.run
"""

from __future__ import annotations

import duckdb

from pipeline.paths import WAREHOUSE
from recon.exceptions import run_reconciliation, write_results


def main() -> None:
    with duckdb.connect(str(WAREHOUSE)) as con:
        exceptions, summary = run_reconciliation(con)
        write_results(con, exceptions, summary)

    print("Reconciliation complete")
    for s in summary.itertuples():
        print(f"  {s.check_name:<18} checked {s.items_checked:>5,}  "
              f"matched {s.match_rate:>7.2%}  exceptions {s.exceptions:>3}")
    print(f"Exceptions by type: {exceptions.exception_type.value_counts().to_dict()}")
    print(f"Total exceptions: {len(exceptions)} (stored in recon.exceptions)")


if __name__ == "__main__":
    main()
