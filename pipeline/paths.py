"""Project paths shared by every module."""

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
EXPORT_DIR = ROOT / "data" / "exports"
WAREHOUSE = ROOT / "data" / "warehouse.duckdb"
DBT_DIR = ROOT / "dbt"


def dbt_command() -> list[str]:
    """The dbt executable, or dbt run through this Python if it is not on PATH
    (as on Streamlit Community Cloud)."""
    exe = shutil.which("dbt")
    return [exe] if exe else [sys.executable, "-m", "dbt.cli.main"]
