"""Project paths shared by every module."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
EXPORT_DIR = ROOT / "data" / "exports"
WAREHOUSE = ROOT / "data" / "warehouse.duckdb"
DBT_DIR = ROOT / "dbt"
