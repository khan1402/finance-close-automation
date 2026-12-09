"""Nothing reaches the ledger without human sign-off.

Runs on a small in-memory database, so each test starts from a clean state.
"""

from __future__ import annotations

import duckdb
import pytest

from controls.approval import ApprovalError, act, build_review_queue
from controls.audit import audit_trail

REVIEWER = "zeeshan.khan"


@pytest.fixture
def con():
    db = duckdb.connect(":memory:")
    db.execute("CREATE SCHEMA staging; CREATE SCHEMA recon; CREATE SCHEMA agent")
    db.execute("""CREATE TABLE staging.stg_gl AS SELECT * FROM (VALUES
        ('JE-000900', 1, 'FI01', '6200', 'SAL', 500.00, 0.00, 'SKY-00020'),
        ('JE-000900', 2, 'FI01', '2870', 'NONE', 0.00, 500.00, 'SKY-00020'))
        t(entry_id, line_no, entity_code, account_code, cost_center_code, debit, credit,
          reference)""")
    db.execute("""CREATE TABLE recon.exceptions AS SELECT * FROM (VALUES
        ('EXC-0001', 'duplicate_invoice', 'duplicate', 'FI01', '2026-11', 'SKY-00020',
         500.00, 500.00, 'gl', 'JE-000900', 'JE-000100', 'posted twice', 'open'),
        ('EXC-0002', 'bank_vs_gl', 'missing_in_gl', 'FI01', '2026-11', 'NIM-00010',
         -1200.00, -1200.00, 'bank', 'BT-000050', '', 'no GL entry', 'open'),
        ('EXC-0003', 'payroll_vs_gl', 'rounding', 'FI01', '2026-11', 'PR-2026-11-FI01/ENG',
         84598.07, 0.07, 'gl', 'JE-000200', '', 'rounding', 'open'),
        ('EXC-0004', 'bank_vs_gl', 'timing', 'FI01', '2026-10', 'CVT-00009',
         -4200.00, 0.00, 'bank', 'BT-000060', 'JE-000300', 'timing', 'open'))
        t(exception_id, check_name, exception_type, entity_code, period, reference, amount,
          difference, record_table, record_id, related_id, detail, status)""")
    db.execute("""CREATE TABLE agent.outputs AS SELECT * FROM (VALUES
        ('AGT|OK', 'BVA|OK', '2026-11', 'FI01', '4000', 'ENG', 62755.22, 'Cloud up.', '[]',
         'validated', 'claude-sonnet-5-5', 'variance-v1'),
        ('AGT|BAD', 'BVA|BAD', '2026-11', 'FI01', '3010', 'NONE', -16636.40, 'Guess.', '[]',
         'rejected', 'claude-sonnet-5-5', 'variance-v1'))
        t(output_id, variance_id, period, entity_code, account_code, cost_center_code,
          variance, summary, drivers_json, validation_status, model, prompt_version)""")
    build_review_queue(db)
    yield db
    db.close()


def _posted(con) -> int:
    return con.execute("SELECT count(*) FROM controls.posted_journals").fetchone()[0]


def _status(con, item_id) -> str:
    return con.execute("SELECT status FROM controls.review_items WHERE item_id = ?",
                       [item_id]).fetchone()[0]


# ---------------------------------------------------------------- the gate


def test_queue_starts_with_nothing_posted(con):
    assert _posted(con) == 0
    assert _status(con, "FIX|EXC-0001") == "pending_review"


def test_cannot_post_without_approval(con):
    with pytest.raises(ApprovalError):
        act(con, "FIX|EXC-0001", "post", REVIEWER)
    assert _posted(con) == 0


def test_approve_then_post_writes_balanced_journal(con):
    act(con, "FIX|EXC-0001", "approve", REVIEWER)
    act(con, "FIX|EXC-0001", "post", REVIEWER)
    lines = con.execute("SELECT * FROM controls.posted_journals").df()
    assert len(lines) == 2
    assert round(lines.debit.sum() - lines.credit.sum(), 2) == 0
    assert set(lines.approved_by) == {REVIEWER}
    assert _status(con, "FIX|EXC-0001") == "posted"


def test_rejected_item_can_never_be_posted(con):
    act(con, "FIX|EXC-0002", "reject", REVIEWER, reason="Payment belongs to another entity")
    for action in ("approve", "post"):
        with pytest.raises(ApprovalError):
            act(con, "FIX|EXC-0002", action, REVIEWER)
    assert _posted(con) == 0


def test_rejection_needs_a_reason(con):
    with pytest.raises(ApprovalError, match="reason"):
        act(con, "FIX|EXC-0003", "reject", REVIEWER, reason=" ")


def test_system_cannot_approve_its_own_work(con):
    for actor in ("agent", "recon-engine", ""):
        with pytest.raises(ApprovalError):
            act(con, "AGT|OK", "approve", actor)


def test_explanation_that_failed_validation_is_blocked(con):
    assert _status(con, "AGT|BAD") == "blocked"
    with pytest.raises(ApprovalError, match="failed validation"):
        act(con, "AGT|BAD", "approve", REVIEWER)


def test_timing_difference_has_no_journal_to_post(con):
    act(con, "FIX|EXC-0004", "approve", REVIEWER)
    with pytest.raises(ApprovalError, match="no journal"):
        act(con, "FIX|EXC-0004", "post", REVIEWER)


@pytest.mark.parametrize("text", ["tighten the cloud summary", "",
                                  "Rewrite the explanation as it should appear in the close pack.",
                                  "Cloud up."])
def test_edit_must_be_a_real_explanation(con, text):
    with pytest.raises(ApprovalError):
        act(con, "AGT|OK", "edit", REVIEWER, new_summary=text)


def test_cannot_approve_twice(con):
    act(con, "AGT|OK", "approve", REVIEWER)
    with pytest.raises(ApprovalError):
        act(con, "AGT|OK", "approve", REVIEWER)


# ---------------------------------------------------------------- audit trail


def test_every_action_is_in_the_audit_trail(con):
    act(con, "AGT|OK", "edit", REVIEWER, new_summary="Cloud up 45 % from the GPU training run.")
    act(con, "AGT|OK", "approve", REVIEWER)
    trail = audit_trail(con, "AGT|OK")
    assert list(trail.action) == ["create", "edit", "approve"]
    assert list(trail.actor) == ["agent", REVIEWER, REVIEWER]
    assert "old_summary" in trail.iloc[1].details_json


def test_every_audit_event_has_a_reason(con):
    act(con, "FIX|EXC-0001", "approve", REVIEWER)
    act(con, "FIX|EXC-0001", "post", REVIEWER)
    act(con, "FIX|EXC-0002", "reject", REVIEWER, reason="Payment belongs to another entity")
    act(con, "AGT|OK", "edit", REVIEWER, new_summary="Cloud up 45 % from the GPU training run.",
        reason="Added the size of the increase")
    trail = audit_trail(con)
    assert (trail.reason.str.strip() != "").all()
    by_action = dict(zip(trail.item_id + "/" + trail.action, trail.reason, strict=False))
    assert by_action["FIX|EXC-0002/reject"] == "Payment belongs to another entity"
    assert by_action["AGT|OK/edit"] == "Added the size of the increase"
    assert "debits = credits = 500.00" in by_action["FIX|EXC-0001/post"]


def test_queue_rebuild_keeps_decisions(con):
    act(con, "FIX|EXC-0003", "approve", REVIEWER)
    build_review_queue(con)  # running the close again must not reset approvals
    assert _status(con, "FIX|EXC-0003") == "approved"
