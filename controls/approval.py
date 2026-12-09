"""The approval gate: nothing reaches the ledger without human sign-off.

Two kinds of items wait in one review queue:
  - variance_explanation  an AI explanation that passed the validator
  - exception             a recon exception with a proposed fix; most carry a
                          correcting journal, prepared by code (never by the AI)

State machine:
    pending_review --approve--> approved --post--> posted   (journals only)
    pending_review --reject---> rejected                    (reason required)
    pending_review --edit-----> pending_review              (explanations only)
    blocked        (failed validation: can never be approved)

The only way into controls.posted_journals is post(), and post() refuses
anything that is not approved. tests/test_approval_flow.py proves it.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import duckdb
import pandas as pd

from controls.audit import init_audit, log_event

TRANSITIONS = {
    ("pending_review", "approve"): "approved",
    ("pending_review", "reject"): "rejected",
    ("pending_review", "edit"): "pending_review",
    ("approved", "post"): "posted",
}
SYSTEM_ACTORS = {"agent", "recon-engine"}
MIN_EDIT_LENGTH = 40  # an edited explanation must still be a real explanation


class ApprovalError(Exception):
    """Raised when an action is not allowed by the approval rules."""


# ---------------------------------------------------------------- schema


def init_schema(con: duckdb.DuckDBPyConnection) -> None:
    init_audit(con)
    con.execute("""
        CREATE TABLE IF NOT EXISTS controls.review_items (
            item_id VARCHAR PRIMARY KEY, item_type VARCHAR, source_id VARCHAR,
            period VARCHAR, entity_code VARCHAR, title VARCHAR, summary VARCHAR,
            amount DOUBLE, proposed_action VARCHAR, has_journal BOOLEAN, status VARCHAR,
            prepared_by VARCHAR, created_at VARCHAR, decided_by VARCHAR, decided_at VARCHAR,
            decision_reason VARCHAR
        )""")
    con.execute("""
        CREATE TABLE IF NOT EXISTS controls.journal_proposals (
            item_id VARCHAR, line_no INTEGER, entity_code VARCHAR, account_code VARCHAR,
            cost_center_code VARCHAR, debit DOUBLE, credit DOUBLE, reference VARCHAR,
            description VARCHAR
        )""")
    con.execute("""
        CREATE TABLE IF NOT EXISTS controls.posted_journals (
            item_id VARCHAR, line_no INTEGER, posting_date VARCHAR, entity_code VARCHAR,
            account_code VARCHAR, cost_center_code VARCHAR, debit DOUBLE, credit DOUBLE,
            reference VARCHAR, description VARCHAR, posted_by VARCHAR, posted_at VARCHAR,
            approved_by VARCHAR
        )""")


# ---------------------------------------------------------------- proposals from recon


def _gl_lines(con: duckdb.DuckDBPyConnection, entry_id: str) -> list[tuple]:
    return con.execute(
        "SELECT entity_code, account_code, cost_center_code, debit, credit, reference "
        "FROM staging.stg_gl WHERE entry_id = ? ORDER BY line_no", [entry_id]).fetchall()


def propose_fix(con: duckdb.DuckDBPyConnection, exc: dict) -> tuple[str, list[tuple]]:
    """Return (proposed action, journal lines) for one recon exception.

    Lines are (entity, account, cost_center, debit, credit, reference, description).
    """
    kind, ref, ent = exc["exception_type"], exc["reference"], exc["entity_code"]
    amount = abs(float(exc["amount"]))

    if kind == "duplicate":  # reverse the second posting
        lines = [(e, a, cc, float(c), float(d), r, f"Reverse duplicate {exc['record_id']}")
                 for e, a, cc, d, c, r in _gl_lines(con, exc["record_id"])]
        return f"Reverse duplicate posting {exc['record_id']} of invoice {ref}", lines

    if kind == "missing_in_gl":  # book the vendor payment the bank shows
        return (f"Record bank payment {exc['record_id']} for invoice {ref} in the GL", [
            (ent, "2870", "NONE", amount, 0.0, ref, f"Record payment {ref}"),
            (ent, "1910", "NONE", 0.0, amount, ref, f"Record payment {ref}"),
        ])

    if kind == "missing_in_bank":  # payment never left the bank: reverse it, then investigate
        return (f"Reverse GL payment {exc['record_id']} (no bank transaction) and confirm "
                "with the vendor", [
            (ent, "1910", "NONE", amount, 0.0, ref, f"Reverse unpaid payment {ref}"),
            (ent, "2870", "NONE", 0.0, amount, ref, f"Reverse unpaid payment {ref}"),
        ])

    if kind == "rounding":  # align GL social costs with payroll
        diff = float(exc["difference"])
        cost_center = ref.split("/")[-1]
        expense = (0.0, abs(diff)) if diff > 0 else (abs(diff), 0.0)
        payable = (abs(diff), 0.0) if diff > 0 else (0.0, abs(diff))
        return (f"Adjust employer social costs {cost_center} by {-diff:+.2f} to match payroll", [
            (ent, "5100", cost_center, *expense, ref, "Payroll rounding adjustment"),
            (ent, "2940", "NONE", *payable, ref, "Payroll rounding adjustment"),
        ])

    if kind == "timing":
        return "No journal: timing difference clears when the bank books it next month", []

    return "Investigate manually", []


def build_review_queue(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Load validated agent outputs and recon exceptions into the review queue.

    Idempotent: items already in the queue keep their status and history.
    """
    init_schema(con)
    existing = {r[0] for r in con.execute("SELECT item_id FROM controls.review_items").fetchall()}
    now = datetime.now(UTC).isoformat(timespec="seconds")
    added = {"variance_explanation": 0, "exception": 0}

    outputs = con.execute("""
        SELECT output_id, variance_id, period, entity_code, account_code, cost_center_code,
               variance, summary, drivers_json, validation_status, model, prompt_version
        FROM agent.outputs""").df()
    for o in outputs.itertuples():
        if o.output_id in existing:
            continue
        status = "pending_review" if o.validation_status == "validated" else "blocked"
        title = f"Variance {o.account_code} {o.cost_center_code}: {o.variance:+,.2f} EUR"
        con.execute("INSERT INTO controls.review_items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                    "?, NULL, NULL, NULL)",
                    [o.output_id, "variance_explanation", o.variance_id, o.period, o.entity_code,
                     title, o.summary, float(o.variance), "Publish explanation in close pack",
                     False, status, "agent", now])
        note = ("AI explanation drafted; every source ID and figure validated"
                if status == "pending_review"
                else "AI explanation failed validation, so it is blocked from approval")
        log_event(con, o.output_id, "variance_explanation", "create", None, status, "agent",
                  note,
                  details={"variance_id": o.variance_id, "model": o.model,
                           "prompt_version": o.prompt_version,
                           "sources": json.loads(o.drivers_json)})
        added["variance_explanation"] += 1

    exceptions = con.execute("SELECT * FROM recon.exceptions").df()
    for e in exceptions.to_dict("records"):
        item_id = f"FIX|{e['exception_id']}"
        if item_id in existing:
            continue
        action, lines = propose_fix(con, e)
        title = f"{e['exception_type'].replace('_', ' ').title()}: {e['reference']}"
        con.execute("INSERT INTO controls.review_items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                    "?, NULL, NULL, NULL)",
                    [item_id, "exception", e["exception_id"], e["period"], e["entity_code"],
                     title, e["detail"], float(e["amount"]), action, bool(lines),
                     "pending_review", "recon-engine", now])
        for n, line in enumerate(lines, start=1):
            con.execute("INSERT INTO controls.journal_proposals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [item_id, n, *line])
        log_event(con, item_id, "exception", "create", None, "pending_review", "recon-engine",
                  f"{e['detail'].rstrip('.')}. Proposed: {action}",
                  details={"exception_id": e["exception_id"], "record_id": e["record_id"],
                           "proposed_action": action, "journal_lines": len(lines)})
        added["exception"] += 1
    return added


# ---------------------------------------------------------------- actions


def _item(con: duckdb.DuckDBPyConnection, item_id: str) -> dict:
    df = con.execute("SELECT * FROM controls.review_items WHERE item_id = ?", [item_id]).df()
    if df.empty:
        raise ApprovalError(f"Unknown item {item_id}")
    return df.iloc[0].to_dict()


def act(con: duckdb.DuckDBPyConnection, item_id: str, action: str, actor: str,
        reason: str = "", new_summary: str | None = None) -> str:
    """Apply approve / reject / edit / post to an item. Returns the new status."""
    item = _item(con, item_id)
    status = item["status"]
    if not actor or actor in SYSTEM_ACTORS:
        raise ApprovalError("Only a named person can approve, reject, edit or post")
    if status == "blocked":
        raise ApprovalError(f"{item_id} failed validation and can never be approved")
    new_status = TRANSITIONS.get((status, action))
    if new_status is None:
        raise ApprovalError(f"Cannot {action} an item that is {status}")
    if action == "reject" and not reason.strip():
        raise ApprovalError("A rejection needs a reason")
    if action == "edit":
        text = (new_summary or "").strip()
        if item["item_type"] != "variance_explanation":
            raise ApprovalError("Only explanations can be edited")
        if len(text) < MIN_EDIT_LENGTH or text.lower().startswith("rewrite the explanation"):
            raise ApprovalError(f"The edited explanation must be at least {MIN_EDIT_LENGTH} "
                                "characters of real explanation. Change the existing text "
                                "rather than replacing it with a note.")
        if text == item["summary"]:
            raise ApprovalError("The text is unchanged, so there is nothing to save")
        new_summary = text
    if action == "post" and not item["has_journal"]:
        raise ApprovalError(f"{item_id} has no journal to post")

    now = datetime.now(UTC).isoformat(timespec="seconds")
    reason = reason.strip()
    details: dict = {}
    if action == "edit":
        details = {"old_summary": item["summary"], "new_summary": new_summary}
        con.execute("UPDATE controls.review_items SET summary = ? WHERE item_id = ?",
                    [new_summary, item_id])
    elif action in ("approve", "reject"):
        con.execute("UPDATE controls.review_items SET status = ?, decided_by = ?, "
                    "decided_at = ?, decision_reason = ? WHERE item_id = ?",
                    [new_status, actor, now, reason, item_id])
    elif action == "post":
        details = _post(con, item_id, item, actor, now)
        con.execute("UPDATE controls.review_items SET status = ? WHERE item_id = ?",
                    [new_status, item_id])

    # Every event carries a readable reason. Rejections need the reviewer's own words;
    # for the other actions the reviewer's note is kept if given, otherwise a factual default.
    if not reason:
        if action == "approve":
            reason = ("Approved as proposed" if item["item_type"] == "exception"
                      else "Explanation approved for the close pack")
        elif action == "edit":
            reason = "Wording changed by reviewer; original AI text kept in event details"
        elif action == "post":
            reason = (f"Journal posted on {details['posting_date']}: {details['lines']} lines, "
                      f"debits = credits = {details['total']:,.2f} EUR")

    log_event(con, item_id, item["item_type"], action, status, new_status, actor, reason, details)
    return new_status


def _post(con: duckdb.DuckDBPyConnection, item_id: str, item: dict, actor: str,
          now: str) -> dict:
    lines = con.execute("SELECT * FROM controls.journal_proposals WHERE item_id = ? "
                        "ORDER BY line_no", [item_id]).df()
    if round(lines.debit.sum() - lines.credit.sum(), 2) != 0:
        raise ApprovalError(f"Journal for {item_id} does not balance")
    # Corrections are booked in the period being closed (earlier periods are locked).
    close_period = con.execute("SELECT max(period) FROM controls.review_items").fetchone()[0]
    posting_date = str(pd.Period(close_period, freq="M").end_time.date())
    for line in lines.itertuples():
        con.execute("INSERT INTO controls.posted_journals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                    "?, ?, ?)",
                    [item_id, line.line_no, posting_date, line.entity_code, line.account_code,
                     line.cost_center_code, line.debit, line.credit, line.reference,
                     line.description, actor, now, item["decided_by"]])
    return {"lines": len(lines), "posting_date": posting_date,
            "total": round(float(lines.debit.sum()), 2)}


def queue(con: duckdb.DuckDBPyConnection, status: str | None = None) -> pd.DataFrame:
    sql = "SELECT * FROM controls.review_items"
    params: list = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    return con.execute(sql + " ORDER BY item_type DESC, abs(amount) DESC", params).df()
