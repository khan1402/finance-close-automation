"""Reconciliation exceptions: see the source rows, check the proposed fix, decide."""

from __future__ import annotations

import streamlit as st

from components.ui import (
    badge,
    eur,
    kpi,
    query,
    run_action,
    section,
    setup_page,
    status_badge,
)

setup_page("Reconciliation exceptions", "Everything the reconciliation could not match "
           "automatically. Each item comes with its source rows and a proposed fix.")

TYPE_LABEL = {
    "duplicate": "Duplicate invoice",
    "timing": "Timing difference",
    "missing_in_gl": "Missing in GL",
    "missing_in_bank": "Missing in bank",
    "rounding": "Payroll rounding",
}

data = query("""
    select r.item_id, r.status, r.proposed_action, r.has_journal, r.decided_by, r.decided_at,
           r.decision_reason, e.*
    from controls.review_items r
    join recon.exceptions e on r.source_id = e.exception_id
    where r.item_type = 'exception'
    order by e.exception_type, e.period, e.reference
""")
data["type"] = data.exception_type.map(TYPE_LABEL)

# ---------------------------------------------------------------- summary

counts = data.groupby("type").size()
cols = st.columns(len(TYPE_LABEL))
for col, (key, label) in zip(cols, TYPE_LABEL.items(), strict=True):
    sub = data[data.exception_type == key]
    open_n = int((sub.status == "pending_review").sum())
    with col:
        kpi(label, str(len(sub)), f"{open_n} open" if open_n else "all decided",
            "warn" if open_n else "good")

# ---------------------------------------------------------------- filters and list

st.write("")
f1, f2 = st.columns([2, 1])
types = f1.multiselect("Type", list(TYPE_LABEL.values()), placeholder="All types")
status = f2.selectbox("Status", ["All", "Awaiting review", "Approved", "Posted", "Rejected"])
status_map = {"Awaiting review": "pending_review", "Approved": "approved", "Posted": "posted",
              "Rejected": "rejected"}
view = data.copy()
if types:
    view = view[view.type.isin(types)]
if status != "All":
    view = view[view.status == status_map[status]]

table = view[["exception_id", "type", "entity_code", "period", "reference", "amount",
              "status"]].rename(columns={"exception_id": "ID", "type": "Type",
                                         "entity_code": "Entity", "period": "Period",
                                         "reference": "Reference", "amount": "Amount",
                                         "status": "Status"})
table["Status"] = table.Status.str.replace("_", " ").str.capitalize()
picked = st.dataframe(
    table, hide_index=True, width="stretch", on_select="rerun",
    selection_mode="single-row", height=390,
    column_config={"Amount": st.column_config.NumberColumn(format="%,.2f")})
st.caption("Select a row to see its source records and the proposed fix.")

if view.empty:
    st.info("No exceptions match these filters.")
    st.stop()
rows = picked.selection.rows
e = view.iloc[rows[0]] if rows else view.iloc[0]

# ---------------------------------------------------------------- detail

st.divider()
st.subheader(f"{e.exception_id} · {e.type}")
st.markdown(f"{status_badge(e.status)}{badge(e.entity_code, 'neutral')}"
            f"{badge(e.period, 'neutral')}", unsafe_allow_html=True)
st.write("")
st.markdown(f'<div class="callout">{e.detail}</div>', unsafe_allow_html=True)

section("Source records")
gl_ids = [i for i in (e.record_id, e.related_id) if isinstance(i, str) and i.startswith("JE-")]
bank_ids = [i for i in (e.record_id, e.related_id) if isinstance(i, str) and i.startswith("BT-")]
s1, s2 = st.columns(2, gap="large")
with s1:
    st.markdown("**General ledger**")
    if e.exception_type == "rounding":
        run, cc = e.reference.split("/")
        gl = query("select entry_id, account_code as account, cost_center_code as cc, debit, "
                   "credit from staging.stg_gl where reference = ? and cost_center_code = ? "
                   "and account_code in ('5000', '5100')", [run, cc])
    elif gl_ids:
        gl = query("select entry_id, posting_date, account_code as account, "
                   "cost_center_code as cc, debit, credit, description from staging.stg_gl "
                   "where entry_id in (select unnest(?)) order by entry_id, line_no", [gl_ids])
    else:
        gl = query("select entry_id, posting_date, account_code as account, debit, credit, "
                   "description from staging.stg_gl where reference = ? order by entry_id",
                   [e.reference])
    if gl.empty:
        st.info("No GL entry for this item. That is the problem.")
    else:
        st.dataframe(gl, hide_index=True, width="stretch")
with s2:
    if e.exception_type == "rounding":
        run, cc = e.reference.split("/")
        st.markdown("**Payroll system**")
        pay = query("select run_id, cost_center_code as cc, count(*) as employees, "
                    "sum(gross) as gross, sum(employer_social) as employer_social "
                    "from staging.stg_payroll where run_id = ? and cost_center_code = ? "
                    "group by all", [run, cc])
        st.dataframe(pay, hide_index=True, width="stretch")
    else:
        st.markdown("**Bank statement**")
        bank = (query("select txn_id, booking_date, amount, counterparty, reference "
                      "from staging.stg_bank where txn_id in (select unnest(?))", [bank_ids])
                if bank_ids else
                query("select txn_id, booking_date, amount, counterparty, reference "
                      "from staging.stg_bank where reference = ?", [e.reference]))
        if bank.empty:
            st.info("No bank transaction for this item. That is the problem.")
        else:
            st.dataframe(bank, hide_index=True, width="stretch")

section("Proposed fix")
st.write(e.proposed_action)
if e.has_journal:
    lines = query("select line_no, entity_code as entity, account_code as account, "
                  "cost_center_code as cc, debit, credit, description "
                  "from controls.journal_proposals where item_id = ? order by line_no",
                  [e.item_id])
    st.dataframe(lines, hide_index=True, width="stretch",
                 column_config={"debit": st.column_config.NumberColumn(format="%,.2f"),
                                "credit": st.column_config.NumberColumn(format="%,.2f")})
    st.caption(f"Debits {eur(lines.debit.sum(), 2)} = credits {eur(lines.credit.sum(), 2)}. "
               "Prepared by the reconciliation engine, not by AI.")

section("Decision")
if e.status == "pending_review":
    a1, a2 = st.columns(2)
    if a1.button("Approve fix", type="primary", width="stretch"):
        run_action(e.item_id, "approve")
    with a2.popover("Reject", width="stretch"):
        reason = st.text_input("Reason (required)")
        if st.button("Confirm rejection", width="stretch"):
            run_action(e.item_id, "reject", reason=reason)
elif e.status == "approved" and e.has_journal:
    st.success(f"Approved by {e.decided_by} at {e.decided_at}.")
    if st.button("Post journal to the ledger", type="primary"):
        run_action(e.item_id, "post")
else:
    reason = f": {e.decision_reason}" if e.decision_reason else ""
    st.success(f"{e.status.replace('_', ' ').title()} by {e.decided_by}{reason}")
