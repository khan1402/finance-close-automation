"""Audit trail: every action on every item, and every journal posted."""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from components.ui import eur, kpi, query, section, setup_page

setup_page("Audit trail", "Append-only record of who did what, when and why. Nothing here can "
           "be edited or deleted.")

log = query("select * from controls.audit_log order by event_id desc")
posted = query("select * from controls.posted_journals order by posted_at, item_id, line_no")

k1, k2, k3, k4 = st.columns(4)
with k1:
    kpi("Events recorded", f"{len(log):,}")
with k2:
    kpi("Human decisions", str(int(log.action.isin(["approve", "reject", "edit"]).sum())))
with k3:
    kpi("Journals posted", str(posted.item_id.nunique()))
with k4:
    balanced = round(posted.debit.sum() - posted.credit.sum(), 2) == 0
    kpi("Posted debits = credits", "Yes" if balanced else "No",
        f"{eur(posted.debit.sum(), 2)} each" if len(posted) else "nothing posted yet",
        "good" if balanced else "bad")

# ---------------------------------------------------------------- event log

section("Event log")
f1, f2, f3 = st.columns(3)
actions = f1.multiselect("Action", sorted(log.action.unique()), placeholder="All actions")
actors = f2.multiselect("Actor", sorted(log.actor.unique()), placeholder="All actors")
item = f3.text_input("Item contains", placeholder="e.g. 4000 or EXC-0012")
view = log
if actions:
    view = view[view.action.isin(actions)]
if actors:
    view = view[view.actor.isin(actors)]
if item:
    view = view[view.item_id.str.contains(item, case=False, regex=False)]

table = view[["event_time", "item_id", "action", "from_status", "to_status", "actor",
              "reason"]].copy()
table["from_status"] = table.from_status.fillna("–")
# Stored in UTC (audit standard); shown in the close team's local time.
table["event_time"] = (pd.to_datetime(table.event_time, utc=True)
                       .dt.tz_convert("Europe/Helsinki").dt.strftime("%Y-%m-%d %H:%M:%S"))
for col in ("from_status", "to_status"):
    table[col] = table[col].str.replace("_", " ")
picked = st.dataframe(
    table, hide_index=True, width="stretch", height=320, on_select="rerun",
    selection_mode="single-row",
    column_config={
        "event_time": st.column_config.TextColumn("Time (Helsinki)", width="medium"),
        "item_id": st.column_config.TextColumn("Item", width="medium"),
        "action": st.column_config.TextColumn("Action", width="small"),
        "from_status": st.column_config.TextColumn("From", width="medium"),
        "to_status": st.column_config.TextColumn("To", width="small"),
        "actor": st.column_config.TextColumn("Actor", width="small"),
        "reason": st.column_config.TextColumn("Reason / note", width="large"),
    })
st.caption("Select a row to see the full reason and the evidence recorded with it.")
st.download_button("Download event log (CSV)", log.to_csv(index=False), "audit_log.csv",
                   "text/csv")

if picked.selection.rows:
    event = view.iloc[picked.selection.rows[0]]
    section(f"Event {event.event_id} details")
    st.markdown(f"**{event.action.title()}** of `{event.item_id}` by **{event.actor}**")
    if event.reason:
        st.info(event.reason)
    st.json(json.loads(event.details_json), expanded=1)

# ---------------------------------------------------------------- posted journals

section("Posted journals")
if posted.empty:
    st.info("No journals posted yet. Approve a fix on the Exceptions page, then post it.")
else:
    st.dataframe(
        posted[["item_id", "line_no", "posting_date", "entity_code", "account_code",
                "cost_center_code", "debit", "credit", "description", "approved_by",
                "posted_by"]],
        hide_index=True, width="stretch",
        column_config={
            "item_id": st.column_config.TextColumn("Item"),
            "line_no": st.column_config.NumberColumn("Line", width="small"),
            "posting_date": st.column_config.TextColumn("Posting date"),
            "entity_code": st.column_config.TextColumn("Entity", width="small"),
            "account_code": st.column_config.TextColumn("Account", width="small"),
            "cost_center_code": st.column_config.TextColumn("Cost center", width="small"),
            "debit": st.column_config.NumberColumn("Debit", format="%,.2f"),
            "credit": st.column_config.NumberColumn("Credit", format="%,.2f"),
            "description": st.column_config.TextColumn("Description", width="large"),
            "approved_by": st.column_config.TextColumn("Approved by"),
            "posted_by": st.column_config.TextColumn("Posted by"),
        })
    st.download_button("Download posted journals (CSV)", posted.to_csv(index=False),
                       "posted_journals.csv", "text/csv")
