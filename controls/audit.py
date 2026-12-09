"""Append-only audit trail.

Every change to a review item (created, approved, rejected, edited, posted) is
written here with who, when, the before and after status, the reason, and the
supporting details (source rows, model, prompt version). The module offers no
update or delete function on purpose: history is only ever added to.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import duckdb
import pandas as pd


def init_audit(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("CREATE SCHEMA IF NOT EXISTS controls")
    con.execute("CREATE SEQUENCE IF NOT EXISTS controls.audit_seq START 1")
    con.execute("""
        CREATE TABLE IF NOT EXISTS controls.audit_log (
            event_id INTEGER PRIMARY KEY DEFAULT nextval('controls.audit_seq'),
            event_time VARCHAR, item_id VARCHAR, item_type VARCHAR, action VARCHAR,
            from_status VARCHAR, to_status VARCHAR, actor VARCHAR, reason VARCHAR,
            details_json VARCHAR
        )""")


def log_event(con: duckdb.DuckDBPyConnection, item_id: str, item_type: str, action: str,
              from_status: str | None, to_status: str, actor: str, reason: str = "",
              details: dict | None = None) -> None:
    con.execute(
        "INSERT INTO controls.audit_log (event_time, item_id, item_type, action, from_status, "
        "to_status, actor, reason, details_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [datetime.now(UTC).isoformat(timespec="seconds"), item_id, item_type, action,
         from_status, to_status, actor, reason, json.dumps(details or {}, default=str)],
    )


def audit_trail(con: duckdb.DuckDBPyConnection, item_id: str | None = None) -> pd.DataFrame:
    sql = "SELECT * FROM controls.audit_log"
    params: list = []
    if item_id:
        sql += " WHERE item_id = ?"
        params.append(item_id)
    return con.execute(sql + " ORDER BY event_id", params).df()
