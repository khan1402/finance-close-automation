"""The reconciliation must find every planted error, and nothing else.

The answer key (data/raw/errors_manifest.csv) is written by the data generator
and never loaded into the warehouse, so the recon engine cannot see it.
"""

from __future__ import annotations

import pandas as pd
import pytest

from pipeline.paths import RAW_DIR
from recon.exceptions import run_reconciliation

# How each recon exception type maps to the generator's error categories.
CATEGORY = {
    "duplicate": "duplicate",
    "timing": "timing",
    "missing_in_gl": "missing",
    "missing_in_bank": "missing",
    "rounding": "rounding",
}


@pytest.fixture(scope="module")
def results(warehouse):
    exceptions, summary = run_reconciliation(warehouse)
    manifest = pd.read_csv(RAW_DIR / "errors_manifest.csv")
    exceptions = exceptions.assign(category=exceptions.exception_type.map(CATEGORY))
    return exceptions, manifest


def _is_found(error: pd.Series, exceptions: pd.DataFrame) -> bool:
    same_type = exceptions[exceptions.category == error.error_type]
    return bool(((same_type.record_id == error.record_id)
                 | (same_type.reference == error.reference)).any())


def test_every_planted_error_is_caught(results):
    exceptions, manifest = results
    missed = [e.error_id for _, e in manifest.iterrows() if not _is_found(e, exceptions)]
    caught = len(manifest) - len(missed)
    print(f"\nPlanted errors caught: {caught}/{len(manifest)}")
    assert not missed, f"Recon missed {len(missed)} planted errors: {missed}"


def test_no_false_positives(results):
    exceptions, manifest = results
    assert len(exceptions) == len(manifest), (
        f"{len(exceptions)} exceptions raised for {len(manifest)} planted errors")


@pytest.mark.parametrize("category", ["duplicate", "timing", "missing", "rounding"])
def test_counts_by_category(results, category):
    exceptions, manifest = results
    assert (exceptions.category == category).sum() == (manifest.error_type == category).sum()
