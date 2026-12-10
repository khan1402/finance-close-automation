"""Shared test fixtures: build the warehouse once per test session."""

from __future__ import annotations

import subprocess

import duckdb
import pytest

from pipeline.ingest import ingest
from pipeline.paths import DBT_DIR, WAREHOUSE, dbt_command


@pytest.fixture(scope="session")
def warehouse() -> duckdb.DuckDBPyConnection:
    """Load raw data, run dbt, and return a connection to the fresh warehouse."""
    ingest()
    subprocess.run([*dbt_command(), "build", "--profiles-dir", ".", "--quiet"], cwd=DBT_DIR,
                   check=True)
    con = duckdb.connect(str(WAREHOUSE))
    yield con
    con.close()
