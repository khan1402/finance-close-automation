"""Shared layout, styling, formatting and data access for the Streamlit app."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import duckdb  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from pipeline.paths import WAREHOUSE  # noqa: E402

PERIOD = "2026-11"
PERIOD_LABEL = "November 2026"

TONES = {
    "good": ("#E7F4EC", "#1E6B3A"),
    "bad": ("#FBEAEA", "#9B2C2C"),
    "warn": ("#FDF3E1", "#8A5A00"),
    "info": ("#E8F0F8", "#1F4E79"),
    "neutral": ("#EEF0F3", "#4A5361"),
}
STATUS_TONE = {
    "pending_review": ("Awaiting review", "warn"),
    "approved": ("Approved", "good"),
    "posted": ("Posted", "info"),
    "rejected": ("Rejected", "bad"),
    "blocked": ("Blocked", "bad"),
}

CSS = """
<style>
#MainMenu, footer, [data-testid="stDecoration"] {visibility: hidden;}
.block-container {padding-top: 2rem; padding-bottom: 3rem; max-width: 1280px;}
h1 {font-size: 1.7rem !important; font-weight: 600 !important; margin-bottom: 0 !important;}
h2, h3 {font-weight: 600 !important;}
.subtle {color: #5B6472; font-size: 0.92rem; margin-top: 0.2rem;}
.kpi {background: #F4F6F9; border-radius: 10px; padding: 14px 16px; height: 100%;}
.kpi .label {color: #5B6472; font-size: 0.8rem; text-transform: uppercase;
             letter-spacing: 0.04em;}
.kpi .value {font-size: 1.55rem; font-weight: 600; color: #1A2230; margin-top: 2px;}
.kpi .delta {font-size: 0.85rem; margin-top: 2px;}
.badge {display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 0.78rem;
        font-weight: 600; margin-right: 6px; white-space: nowrap;}
.chip {display: inline-block; padding: 1px 8px; border-radius: 6px; font-size: 0.75rem;
       font-family: ui-monospace, SFMono-Regular, Menlo, monospace; background: #EEF0F3;
       color: #2E3644; margin: 2px 4px 2px 0;}
.step {display: flex; align-items: center; gap: 10px; padding: 7px 0;
       border-bottom: 1px solid #EEF0F3; font-size: 0.93rem;}
.step:last-child {border-bottom: none;}
.dot {width: 22px; height: 22px; border-radius: 50%; display: flex; align-items: center;
      justify-content: center; font-size: 0.75rem; font-weight: 700; flex-shrink: 0;}
.section {font-size: 0.8rem; color: #5B6472; text-transform: uppercase;
          letter-spacing: 0.05em; margin: 1.2rem 0 0.4rem 0; font-weight: 600;}
.callout {border-left: 3px solid #1F4E79; background: #F4F6F9; padding: 10px 14px;
          border-radius: 0 8px 8px 0; font-size: 0.95rem;}
</style>
"""


# ---------------------------------------------------------------- data access


def query(sql: str, params: list | None = None) -> pd.DataFrame:
    with duckdb.connect(str(WAREHOUSE)) as con:
        df = con.execute(sql, params or []).df()
    for col in df.columns:  # show dates as 2026-11-30, not 2026-11-30 00:00:00
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            df[col] = df[col].dt.strftime("%Y-%m-%d")
    return df


def scalar(sql: str, params: list | None = None):
    with duckdb.connect(str(WAREHOUSE)) as con:
        row = con.execute(sql, params or []).fetchone()
    return row[0] if row else None


@st.cache_resource
def _build_lock() -> threading.Lock:
    """One lock per server process, shared by every session and rerun."""
    return threading.Lock()


def _warehouse_ready() -> bool:
    if not WAREHOUSE.exists():
        return False
    try:
        scalar("SELECT count(*) FROM controls.review_items")
        return True
    except duckdb.Error:  # missing tables, or locked by a build in progress
        return False


def ensure_warehouse() -> None:
    """Build the warehouse on first start (e.g. on Streamlit Community Cloud).

    Only one build runs at a time: a rerun or a second visitor that arrives while the
    close is running waits for it instead of starting a second, colliding build.
    """
    if _warehouse_ready():
        return
    from pipeline.run_close import run_close

    with st.spinner("Running the month-end close for the first time (about a minute)..."):
        with _build_lock():
            if not _warehouse_ready():
                run_close(quiet=True)


# ---------------------------------------------------------------- formatting


def eur(value: float, decimals: int = 0, sign: bool = False) -> str:
    if value is None or pd.isna(value):
        return "–"
    text = f"{abs(value):,.{decimals}f}"
    if sign:
        prefix = "+" if value > 0 else "−" if value < 0 else ""
    else:
        prefix = "−" if value < 0 else ""
    return f"{prefix}{text}"


def badge(text: str, tone: str = "neutral") -> str:
    bg, fg = TONES[tone]
    return f'<span class="badge" style="background:{bg};color:{fg}">{text}</span>'


def status_badge(status: str) -> str:
    label, tone = STATUS_TONE.get(status, (status, "neutral"))
    return badge(label, tone)


def chips(ids: list[str]) -> str:
    return "".join(f'<span class="chip">{i}</span>' for i in ids)


def kpi(label: str, value: str, delta: str = "", tone: str = "neutral") -> None:
    color = TONES[tone][1] if delta else "#5B6472"
    st.markdown(
        f'<div class="kpi"><div class="label">{label}</div><div class="value">{value}</div>'
        f'<div class="delta" style="color:{color}">{delta or "&nbsp;"}</div></div>',
        unsafe_allow_html=True)


def section(title: str) -> None:
    st.markdown(f'<div class="section">{title}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------- page frame


def setup_page(title: str, subtitle: str) -> None:
    st.set_page_config(page_title=f"{title} · Finance Close", page_icon="📒", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)
    ensure_warehouse()
    _sidebar()
    st.title(title)
    st.markdown(f'<div class="subtle">{subtitle}</div>', unsafe_allow_html=True)
    st.write("")


def _sidebar() -> None:
    with st.sidebar:
        st.markdown("### Finance Close Automation")
        st.markdown(f'<div class="subtle">Aurora Demo Oy and OÜ · {PERIOD_LABEL} close<br>'
                    "Synthetic data</div>", unsafe_allow_html=True)
        st.write("")
        # Widget values are cleared when you switch pages, so the name is kept in a
        # separate session key and fed back into the box on every page.
        st.text_input("Reviewer", value=st.session_state.get("reviewer_name", ""),
                      key="reviewer_input", placeholder="Your name",
                      help="Approvals are recorded under this name.",
                      on_change=lambda: st.session_state.update(
                          reviewer_name=st.session_state.reviewer_input.strip()))
        pending = scalar("SELECT count(*) FROM controls.review_items "
                         "WHERE status = 'pending_review'")
        st.caption(f"{pending} items awaiting review")
        st.divider()
        if st.button("Reset demo", help="Clear all decisions and the audit trail, then rebuild "
                                         "the review queue.", width="stretch"):
            with duckdb.connect(str(WAREHOUSE)) as con:
                from controls.approval import build_review_queue

                con.execute("DROP SCHEMA IF EXISTS controls CASCADE")
                build_review_queue(con)
            st.toast("Demo reset: all items are back to awaiting review.")
            st.rerun()
        st.caption("Built with Python, DuckDB, dbt, Claude and Streamlit.")


def reviewer() -> str:
    return (st.session_state.get("reviewer_name") or "").strip()


def run_action(item_id: str, action: str, reason: str = "", new_summary: str | None = None) -> None:
    """Apply an approval action and refresh the page, or show why it is not allowed."""
    from controls.approval import ApprovalError, act

    name = reviewer()
    if not name:
        st.warning("Enter your name as reviewer in the sidebar first.")
        return
    try:
        with duckdb.connect(str(WAREHOUSE)) as con:
            new_status = act(con, item_id, action, name, reason=reason, new_summary=new_summary)
    except ApprovalError as exc:
        st.error(str(exc))
        return
    st.toast(f"{item_id}: {STATUS_TONE.get(new_status, (new_status,))[0]}")
    st.rerun()
