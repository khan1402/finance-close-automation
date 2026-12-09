"""Variance review: read the AI explanation, check its evidence, then decide."""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from components.ui import (
    PERIOD,
    badge,
    chips,
    eur,
    kpi,
    query,
    run_action,
    section,
    setup_page,
    status_badge,
)

setup_page("Variance review", "Claude explains each material variance from the data. Code "
           "checks every figure and source. You decide what goes into the close pack.")

items = query("""
    select r.item_id, r.status, r.summary as reviewed_summary, r.decided_by, r.decided_at,
           r.decision_reason, o.*, a.account_name, c.cost_center_name
    from controls.review_items r
    join agent.outputs o on o.output_id = r.item_id
    join marts.dim_account a using (account_code)
    join marts.dim_cost_center c using (cost_center_code)
    where r.item_type = 'variance_explanation'
    order by abs(o.variance) desc
""")
if items.empty:
    st.info("No variance explanations yet. Run `python -m pipeline.run_close --live`.")
    st.stop()


def _label(i: int) -> str:
    r = items.iloc[i]
    mark = {"approved": "✓ ", "rejected": "✗ ", "posted": "✓ "}.get(r.status, "")
    cc = "" if r.cost_center_code == "NONE" else f" · {r.cost_center_code}"
    return f"{mark}{r.account_name}{cc}   {eur(r.variance, sign=True)}"


# ---------------------------------------------------------------- evidence lookup


def evidence(ids: list[str]) -> list[tuple[str, pd.DataFrame]]:
    """Fetch the source rows behind cited IDs, so the reviewer can check them."""
    groups = {
        "GL entries": [i for i in ids if i.startswith("JE-")],
        "Invoices": [i for i in ids if i.startswith("INV-")],
        "Employees": [i for i in ids if i[:1] == "E" and i[1:].isdigit()],
        "Customers": [i for i in ids if i[:1] == "C" and i[1:].isdigit()],
        "Payroll runs": [i for i in ids if i.startswith("PR-")],
        "Variance line": [i for i in ids if i.startswith("BVA|")],
    }
    sql = {
        "GL entries": """select entry_id, line_no, posting_date, account_code as account,
            cost_center_code as cc, debit, credit, reference, description
            from staging.stg_gl where entry_id in (select unnest(?)) order by entry_id, line_no""",
        "Invoices": """select invoice_id, customer_id, invoice_date, subscription_amount,
            usage_amount, total_amount from staging.stg_ar_invoices
            where invoice_id in (select unnest(?))""",
        "Employees": f"""select e.employee_id, e.cost_center_code as cc, e.start_month,
            e.planned_start_month, e.monthly_salary, p.employer_social
            from staging.stg_employees e left join staging.stg_payroll p
              on p.employee_id = e.employee_id and p.period = '{PERIOD}'
            where e.employee_id in (select unnest(?)) order by e.employee_id""",
        "Customers": f"""select customer_id, customer_name, actual_subscription,
            planned_subscription, actual_usage, planned_usage,
            subscription_variance + usage_variance as variance_vs_plan
            from marts.fct_revenue_by_customer
            where period = '{PERIOD}' and customer_id in (select unnest(?))""",
        "Payroll runs": """select 'PR-' || period || '-' || entity_code as run_id,
            cost_center_code as cc, count(*) as headcount, sum(gross) as gross,
            sum(employer_social) as employer_social from staging.stg_payroll
            where 'PR-' || period || '-' || entity_code in (select unnest(?))
            group by all order by run_id, cc""",
        "Variance line": """select 'BVA|' || period || '|' || entity_code || '|' || account_code
            || '|' || cost_center_code as variance_id, actual, budget, variance
            from marts.fct_budget_vs_actual where 'BVA|' || period || '|' || entity_code || '|'
            || account_code || '|' || cost_center_code in (select unnest(?))""",
    }
    return [(name, query(sql[name], [found])) for name, found in groups.items() if found]


# ---------------------------------------------------------------- layout

nav, detail = st.columns([1, 2.6], gap="large")
with nav:
    section(f"{len(items)} material variances")
    choice = st.radio("Variance", range(len(items)), format_func=_label,
                      label_visibility="collapsed")
    st.caption("Material means at least 5,000 EUR and 2.5 % of budget.")

row = items.iloc[choice]
drivers = json.loads(row.drivers_json)
issues = json.loads(row.validation_issues_json)
tools = json.loads(row.tool_calls_json)

with detail:
    cc_name = "" if row.cost_center_code == "NONE" else f" · {row.cost_center_name}"
    st.subheader(f"{row.account_name}{cc_name} ({row.entity_code})")
    tone = {"high": "good", "medium": "warn", "low": "bad"}[row.confidence]
    valid = (badge("✓ Validated", "good") if row.validation_status == "validated"
             else badge("✗ Failed validation", "bad"))
    st.markdown(f"{status_badge(row.status)}{valid}{badge(row.nature.title(), 'info')}"
                f"{badge(f'{row.confidence.title()} confidence', tone)}",
                unsafe_allow_html=True)
    st.write("")

    k1, k2, k3 = st.columns(3)
    unfavourable = not bool(query("select is_favourable from marts.fct_budget_vs_actual "
                                  "where 'BVA|' || period || '|' || entity_code || '|' || "
                                  "account_code || '|' || cost_center_code = ?",
                                  [row.variance_id]).iloc[0, 0])
    with k1:
        kpi("Actual", eur(row.actual, 2))
    with k2:
        kpi("Budget", eur(row.budget, 2))
    with k3:
        kpi("Variance", eur(row.variance, 2, sign=True),
            "unfavourable" if unfavourable else "favourable", "bad" if unfavourable else "good")
    st.caption("Actual, budget and variance are calculated in SQL, not by the AI.")

    section("Explanation")
    st.markdown(f'<div class="callout">{row.reviewed_summary}</div>', unsafe_allow_html=True)
    if row.reviewed_summary != row.summary:
        st.caption("Edited by a reviewer. The original AI text is kept in the audit trail.")

    section("Drivers")
    for n, d in enumerate(drivers, start=1):
        with st.container(border=True):
            top = st.columns([5, 1.3])
            top[0].markdown(f"**{n}.** {d['description']}")
            if d.get("amount") is not None:
                top[1].markdown(f"<div style='text-align:right;font-weight:600'>"
                                f"{eur(d['amount'], 2, sign=True)}</div>",
                                unsafe_allow_html=True)
            st.markdown(chips(d["source_ids"]), unsafe_allow_html=True)
            with st.expander("Show evidence"):
                for name, df in evidence(d["source_ids"]):
                    st.markdown(f"**{name}**")
                    st.dataframe(df, hide_index=True, width="stretch")

    if row.suggested_action:
        section("Suggested action")
        st.write(row.suggested_action)

    with st.expander("How this explanation was produced"):
        st.markdown(f"- **Model:** `{row.model}` · **Prompt:** `{row.prompt_version}` · "
                    f"**Generated:** {row.generated_at}")
        st.markdown("- **Tool calls:** " + ", ".join(
            f"`{t['tool']}({', '.join(f'{k}={v}' for k, v in t['args'].items())})`"
            for t in tools))
        repairs = json.loads(row.repair_attempts_json or "[]")
        for findings in repairs:
            st.markdown("- **First answer rejected by the validator:** " + "; ".join(findings)
                        + ". Claude was given the findings once and corrected the answer.")
        if issues:
            st.markdown("- **Validator found:** " + "; ".join(issues))
        else:
            st.markdown("- **Validator:** every cited source ID and every figure was found in "
                        "the tool results.")

    # ------------------------------------------------------------ decision
    section("Decision")
    if row.status == "pending_review":
        a1, a2, a3 = st.columns(3)
        if a1.button("Approve", type="primary", width="stretch"):
            run_action(row.item_id, "approve")
        with a2.popover("Edit wording", width="stretch"):
            text = st.text_area("Explanation text", value=row.reviewed_summary, height=160)
            why = st.text_input("Why are you changing it? (optional)")
            st.caption("Change the words above, then save. The original AI text stays in "
                       "the audit trail.")
            if st.button("Save edit", width="stretch"):
                run_action(row.item_id, "edit", reason=why, new_summary=text)
        with a3.popover("Reject", width="stretch"):
            reason = st.text_input("Reason (required)")
            if st.button("Confirm rejection", width="stretch"):
                run_action(row.item_id, "reject", reason=reason)
    elif row.status == "blocked":
        st.error("This explanation failed validation, so it cannot be approved.")
    else:
        verb = "Approved" if row.status == "approved" else row.status.title()
        reason = f": {row.decision_reason}" if row.decision_reason else ""
        st.success(f"{verb} by {row.decided_by} at {row.decided_at}{reason}")
