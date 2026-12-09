"""Build the review queue from agent outputs and recon exceptions.

Run:  python -m controls.run
"""

from __future__ import annotations

import duckdb

from controls.approval import build_review_queue, queue
from pipeline.paths import WAREHOUSE


def main() -> None:
    with duckdb.connect(str(WAREHOUSE)) as con:
        added = build_review_queue(con)
        items = queue(con)
    print(f"Added {added['variance_explanation']} explanations and {added['exception']} "
          "exceptions to the review queue")
    summary = items.groupby(["item_type", "status"]).size()
    for (item_type, status), n in summary.items():
        print(f"  {item_type:<22}{status:<16}{n:>3}")
    print(f"Journals proposed: {int(items.has_journal.sum())} "
          "(nothing is posted until a person approves it)")


if __name__ == "__main__":
    main()
