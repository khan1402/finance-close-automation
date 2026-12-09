"""Close overview: where the November close stands and what needs attention."""

from __future__ import annotations

import json

import plotly.graph_objects as go
import streamlit as st

from components.ui import (
    PERIOD,
    PERIOD_LABEL,
    ROOT,
    eur,
    kpi,
    query,
    scalar,
    section,
    setup_page,
)

setup_page(f"{PERIOD_LABEL} close", "Month-end close status for Aurora Demo Oy (FI) and "
           "Aurora Demo OÜ (EE). All amounts in EUR.")

GOOD, BAD, NAVY, GREY = "#2E8B57", "#C0392B", "#1F4E79", "#9AA5B4"

# ---------------------------------------------------------------- P&L headline

pl = query("""
    select a.pl_group, a.pl_sort, a.account_type,
           sum(v.actual) as actual, sum(v.budget) as budget
    from marts.fct_budget_vs_actual v join marts.dim_account a using (account_code)
    where v.period = ?
    group by all order by a.pl_sort
""", [PERIOD])
rev = pl[pl.account_type == "revenue"][["actual", "budget"]].sum()
cost = pl[pl.account_type == "expense"][["actual", "budget"]].sum()
result_actual, result_budget = rev.actual - cost.actual, rev.budget - cost.budget

c1, c2, c3 = st.columns(3)
with c1:
    d = rev.actual - rev.budget
    kpi("Revenue", eur(rev.actual), f"{eur(d, sign=True)} vs budget", "good" if d >= 0 else "bad")
with c2:
    d = cost.actual - cost.budget
    kpi("Costs", eur(cost.actual), f"{eur(d, sign=True)} vs budget", "bad" if d > 0 else "good")
with c3:
    d = result_actual - result_budget
    kpi("Operating result", eur(result_actual), f"{eur(d, sign=True)} vs budget",
        "good" if d >= 0 else "bad")

# ---------------------------------------------------------------- close status

items = query("select item_type, status, has_journal from controls.review_items")
recon = query("select * from recon.summary")
validated = scalar("select count(*) from agent.outputs where validation_status = 'validated'")
explained = scalar("select count(*) from agent.outputs")
open_exc = int(((items.item_type == "exception") & (items.status == "pending_review")).sum())
decided = int(items.status.isin(["approved", "rejected", "posted"]).sum())
journals_total = int(items.has_journal.sum())
journals_posted = scalar("select count(distinct item_id) from controls.posted_journals")
bank_rate = float(recon.loc[recon.check_name == "bank_vs_gl", "match_rate"].iloc[0])

st.write("")
k1, k2, k3, k4 = st.columns(4)
with k1:
    kpi("Bank match rate", f"{bank_rate:.1%}", "auto-matched GL and bank items")
with k2:
    kpi("Open exceptions", str(open_exc), "of 25 found by reconciliation",
        "warn" if open_exc else "good")
with k3:
    kpi("Explanations validated", f"{validated}/{explained}", "every figure traced to source",
        "good" if validated == explained else "warn")
with k4:
    kpi("Journals posted", f"{journals_posted}/{journals_total}", "only after approval")

# ---------------------------------------------------------------- checklist and P&L

def _dbt_result() -> tuple[int, bool]:
    """Number of dbt models and tests in the last build, and whether all passed."""
    path = ROOT / "dbt" / "target" / "run_results.json"
    try:
        results = json.loads(path.read_text())["results"]
    except (OSError, KeyError, ValueError):
        return 0, False
    return len(results), all(r["status"] in ("success", "pass") for r in results)


dbt_nodes, dbt_ok = _dbt_result()

left, right = st.columns([1, 1.35], gap="large")
with left:
    section("Close checklist")
    steps = [
        ("Data loaded and tested",
         f"{dbt_nodes} dbt models and data tests passed" if dbt_ok
         else "dbt build has not passed; run the close again", dbt_ok),
        ("Reconciliation run", f"{int(recon.exceptions.sum())} exceptions found across "
                               "bank, invoices and payroll", True),
        ("Variances explained", f"{validated} of {explained} explanations passed validation",
         validated == explained),
        ("Review decisions", f"{decided} of {len(items)} items decided", decided == len(items)),
        ("Corrections posted", f"{journals_posted} of {journals_total} journals posted",
         journals_posted == journals_total),
    ]
    html = ""
    for i, (title, detail, done) in enumerate(steps, start=1):
        bg, fg = ("#E7F4EC", "#1E6B3A") if done else ("#EEF0F3", "#4A5361")
        mark = "✓" if done else str(i)
        html += (f'<div class="step"><div class="dot" style="background:{bg};color:{fg}">'
                 f'{mark}</div><div><b>{title}</b><br><span class="subtle">{detail}</span>'
                 "</div></div>")
    st.markdown(html, unsafe_allow_html=True)
    st.write("")
    st.page_link("pages/2_Variance_Review.py", label="Review variance explanations", icon="📝")
    st.page_link("pages/1_Exceptions.py", label="Resolve reconciliation exceptions", icon="🔎")

with right:
    section(f"Profit and loss, {PERIOD_LABEL}")
    rows = []
    for g in pl.itertuples():
        var = g.actual - g.budget
        fav = var >= 0 if g.account_type == "revenue" else var <= 0
        rows.append({"Line": g.pl_group, "Actual": g.actual, "Budget": g.budget,
                     "Variance": var, "Var %": var / g.budget if g.budget else 0,
                     "Favourable": "✓" if fav else "✗"})
    rows.append({"Line": "Operating result", "Actual": result_actual, "Budget": result_budget,
                 "Variance": result_actual - result_budget,
                 "Var %": (result_actual - result_budget) / result_budget,
                 "Favourable": "✓" if result_actual >= result_budget else "✗"})
    st.dataframe(
        rows, hide_index=True, width="stretch",
        column_config={
            "Actual": st.column_config.NumberColumn(format="%,.0f"),
            "Budget": st.column_config.NumberColumn(format="%,.0f"),
            "Variance": st.column_config.NumberColumn(format="%+,.0f"),
            "Var %": st.column_config.NumberColumn(format="percent"),
            "Favourable": st.column_config.TextColumn(width="small"),
        })

# ---------------------------------------------------------------- charts

c_left, c_right = st.columns(2, gap="large")
with c_left:
    section("Largest variances vs budget")
    top = query("""
        select a.account_name || ' · ' || v.entity_code
                   || case when v.cost_center_code = 'NONE' then ''
                           else ' ' || v.cost_center_code end as label,
               v.variance, v.is_favourable
        from marts.fct_budget_vs_actual v join marts.dim_account a using (account_code)
        where v.period = ? order by abs(v.variance) desc limit 8
    """, [PERIOD]).iloc[::-1]
    fig = go.Figure(go.Bar(
        x=top.variance, y=top.label, orientation="h",
        marker_color=[GOOD if f else BAD for f in top.is_favourable],
        text=[eur(v, sign=True) for v in top.variance], textposition="outside",
        cliponaxis=False, hovertemplate="%{y}<br>%{x:+,.0f} EUR<extra></extra>"))
    pad = top.variance.abs().max() * 0.45
    fig.update_layout(height=340, margin=dict(l=0, r=10, t=10, b=10), plot_bgcolor="white",
                      xaxis=dict(showgrid=True, gridcolor="#EEF0F3", zeroline=True,
                                 zerolinecolor="#9AA5B4", tickformat=",.0f",
                                 range=[min(top.variance.min(), 0) - pad,
                                        max(top.variance.max(), 0) + pad]),
                      yaxis=dict(tickfont=dict(size=12)), showlegend=False)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    st.caption("Green is favourable, red is unfavourable.")

with c_right:
    section("Monthly revenue and costs vs budget")
    trend = query("""
        select v.period, a.account_type, sum(v.actual) as actual, sum(v.budget) as budget
        from marts.fct_budget_vs_actual v join marts.dim_account a using (account_code)
        group by all order by v.period
    """)
    fig = go.Figure()
    for kind, color, name in (("revenue", NAVY, "Revenue"), ("expense", "#D4882B", "Costs")):
        t = trend[trend.account_type == kind]
        fig.add_trace(go.Scatter(x=t.period, y=t.actual, name=f"{name} actual",
                                 line=dict(color=color, width=2.5), mode="lines+markers"))
        fig.add_trace(go.Scatter(x=t.period, y=t.budget, name=f"{name} budget",
                                 line=dict(color=color, width=1.5, dash="dot")))
    fig.update_layout(height=340, margin=dict(l=0, r=10, t=10, b=10), plot_bgcolor="white",
                      yaxis=dict(gridcolor="#EEF0F3", tickformat=",.0f"),
                      legend=dict(orientation="h", y=-0.18, font=dict(size=11)),
                      hovermode="x unified")
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
