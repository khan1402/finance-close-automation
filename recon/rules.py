"""Matching rules for the month-end reconciliation.

Each rule is a pure function on DataFrames: it takes source data and returns
matches and exceptions. No database access and no AI here, so every rule is
deterministic and unit-testable.

Rules:
  1. Bank vs GL cash      exact match, timing window, unmatched on either side
  2. Duplicate invoices   same vendor invoice posted more than once
  3. Payroll vs GL        payroll totals vs GL salary and social cost lines
"""

from __future__ import annotations

import pandas as pd

TIMING_WINDOW_DAYS = 5
DUPLICATE_WINDOW_DAYS = 5
ROUNDING_TOLERANCE = 1.00


def _cents(series: pd.Series) -> pd.Series:
    return (series.astype(float) * 100).round().astype("int64")


def _exception(check: str, exception_type: str, entity: str, period: str, reference: str,
               amount: float, difference: float, record_table: str, record_id: str,
               related_id: str, detail: str) -> dict:
    return {
        "check_name": check, "exception_type": exception_type, "entity_code": entity,
        "period": period, "reference": reference, "amount": round(float(amount), 2),
        "difference": round(float(difference), 2), "record_table": record_table,
        "record_id": record_id, "related_id": related_id, "detail": detail,
    }


# ---------------------------------------------------------------- 1. bank vs GL


def match_bank_to_gl(gl_cash: pd.DataFrame, bank: pd.DataFrame,
                     window_days: int = TIMING_WINDOW_DAYS) -> tuple[pd.DataFrame, list[dict]]:
    """Match GL cash movements to bank transactions one-to-one.

    gl_cash: entry_id, entity_code, reference, posting_date, amount (inflow positive)
    bank:    txn_id, entity_code, reference, booking_date, amount (inflow positive)
    """
    gl = gl_cash.assign(cents=_cents(gl_cash.amount))
    bk = bank.assign(cents=_cents(bank.amount))
    pairs = gl.merge(bk, on=["entity_code", "reference", "cents"], suffixes=("_gl", "_bank"))
    pairs["day_gap"] = (pd.to_datetime(pairs.booking_date)
                        - pd.to_datetime(pairs.posting_date)).dt.days.abs()
    pairs = pairs[pairs.day_gap <= window_days].sort_values(["day_gap", "entry_id", "txn_id"])

    used_gl: set[str] = set()
    used_bank: set[str] = set()
    matches: list[dict] = []
    exceptions: list[dict] = []
    for p in pairs.itertuples():
        if p.entry_id in used_gl or p.txn_id in used_bank:
            continue
        used_gl.add(p.entry_id)
        used_bank.add(p.txn_id)
        matches.append({"entry_id": p.entry_id, "txn_id": p.txn_id, "day_gap": p.day_gap,
                        "match_rule": "exact" if p.day_gap == 0 else "timing"})
        if p.day_gap > 0:
            gl_period = str(p.posting_date)[:7]
            bank_period = str(p.booking_date)[:7]
            note = " across month-end" if gl_period != bank_period else ""
            exceptions.append(_exception(
                "bank_vs_gl", "timing", p.entity_code, gl_period, p.reference, p.amount_gl, 0,
                "bank", p.txn_id, p.entry_id,
                f"GL {p.posting_date}, bank {p.booking_date}: {p.day_gap} days apart{note}"))

    for r in bk[~bk.txn_id.isin(used_bank)].itertuples():
        exceptions.append(_exception(
            "bank_vs_gl", "missing_in_gl", r.entity_code, str(r.booking_date)[:7], r.reference,
            r.amount, r.amount, "bank", r.txn_id, "",
            f"Bank transaction {r.counterparty} {r.amount:,.2f} has no GL entry"))
    for r in gl[~gl.entry_id.isin(used_gl)].itertuples():
        exceptions.append(_exception(
            "bank_vs_gl", "missing_in_bank", r.entity_code, str(r.posting_date)[:7], r.reference,
            r.amount, r.amount, "gl", r.entry_id, "",
            f"GL cash entry {r.amount:,.2f} has no bank transaction"))

    return pd.DataFrame(matches), exceptions


# ---------------------------------------------------------------- 2. duplicates


def find_duplicate_invoices(ap: pd.DataFrame,
                            window_days: int = DUPLICATE_WINDOW_DAYS) -> list[dict]:
    """Flag vendor invoices posted more than once (same entity, reference and amount).

    ap: entry_id, entity_code, reference, description, posting_date, amount
    """
    exceptions: list[dict] = []
    df = ap.assign(cents=_cents(ap.amount), posting_date=pd.to_datetime(ap.posting_date))
    for _, group in df.sort_values(["posting_date", "entry_id"]).groupby(
            ["entity_code", "reference", "cents"]):
        if len(group) < 2:
            continue
        original = group.iloc[0]
        for dup in group.iloc[1:].itertuples():
            gap = (dup.posting_date - original.posting_date).days
            if gap > window_days:
                continue
            exceptions.append(_exception(
                "duplicate_invoice", "duplicate", dup.entity_code,
                dup.posting_date.strftime("%Y-%m"), dup.reference, dup.amount, dup.amount,
                "gl", dup.entry_id, original.entry_id,
                f"Invoice {dup.reference} from {dup.description} already posted in "
                f"{original.entry_id} ({gap} days earlier)"))
    return exceptions


# ---------------------------------------------------------------- 3. payroll vs GL


def reconcile_payroll(payroll: pd.DataFrame, gl_payroll: pd.DataFrame,
                      tolerance: float = ROUNDING_TOLERANCE) -> list[dict]:
    """Compare payroll totals with GL salary (5000) and social cost (5100) lines.

    payroll:    entity_code, period, cost_center_code, gross, employer_social
    gl_payroll: entry_id, reference, entity_code, period, cost_center_code, account_code, amount
    """
    measures = {"5000": ("gross", "Salaries"), "5100": ("employer_social", "Employer social costs")}
    pay = payroll.groupby(["entity_code", "period", "cost_center_code"], as_index=False)[
        ["gross", "employer_social"]].sum()
    exceptions: list[dict] = []
    for account, (column, label) in measures.items():
        gl = gl_payroll[gl_payroll.account_code == account]
        merged = pay.merge(gl, on=["entity_code", "period", "cost_center_code"], how="outer",
                           indicator="merge_flag")
        for r in merged.itertuples():
            payroll_amt = float(getattr(r, column)) if r.merge_flag != "right_only" else 0.0
            gl_amt = float(r.amount) if r.merge_flag != "left_only" else 0.0
            diff = round(gl_amt - payroll_amt, 2)
            if diff == 0:
                continue
            kind = "rounding" if abs(diff) <= tolerance else "payroll_mismatch"
            ref = f"{r.reference}/{r.cost_center_code}" if isinstance(r.reference, str) else ""
            exceptions.append(_exception(
                "payroll_vs_gl", kind, r.entity_code, r.period, ref, gl_amt, diff, "gl",
                r.entry_id if isinstance(r.entry_id, str) else "", "",
                f"{label} {r.cost_center_code}: GL {gl_amt:,.2f} vs payroll {payroll_amt:,.2f} "
                f"({diff:+.2f})"))
    return exceptions
