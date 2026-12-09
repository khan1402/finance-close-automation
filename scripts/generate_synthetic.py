"""Generate synthetic finance data for the Aurora Demo company.

How it works:
  1. Read config/company.yaml (company, people, customers, vendors, stories).
  2. Simulate business events month by month: salaries, usage, customer
     invoices and payments, vendor invoices and payments, bank fees.
  3. Write each event into every system that would see it (GL, bank,
     payroll, AR), so the data is consistent by construction.
  4. Build the budget from the plan, so real business stories show up
     as variances.
  5. Plant the data errors and record each one in errors_manifest.csv.
  6. Check that every journal balances and the error count is right.

Run:  python scripts/generate_synthetic.py
"""

from __future__ import annotations

import calendar
import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from faker import Faker

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "company.yaml"
OUT_DIR = ROOT / "data" / "raw"

TAX_AUTHORITY = {"FI01": "Finnish Tax Administration", "EE01": "Estonian Tax and Customs Board"}


# ---------------------------------------------------------------- helpers


def month_range(first: str, last: str) -> list[str]:
    """Return ['2025-12', '2026-01', ...] inclusive."""
    y, m = map(int, first.split("-"))
    out = []
    while f"{y:04d}-{m:02d}" <= last:
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def month_end(month: str) -> date:
    y, m = map(int, month.split("-"))
    return date(y, m, calendar.monthrange(y, m)[1])


def month_day(month: str, day: int) -> date:
    y, m = map(int, month.split("-"))
    return date(y, m, min(day, calendar.monthrange(y, m)[1]))


def next_month(month: str) -> str:
    y, m = map(int, month.split("-"))
    return f"{y + (m == 12):04d}-{(m % 12) + 1:02d}"


def r2(x: float) -> float:
    return round(float(x) + 0.0, 2)


# ---------------------------------------------------------------- books


@dataclass
class Books:
    """Holds every system's records while the simulation runs."""

    gl: dict[str, dict] = field(default_factory=dict)  # entry_id -> entry
    bank: dict[str, dict] = field(default_factory=dict)  # txn_id -> row
    payroll: list[dict] = field(default_factory=list)
    ar_invoices: list[dict] = field(default_factory=list)
    usage: list[dict] = field(default_factory=list)
    ap_payments: list[dict] = field(default_factory=list)  # links GL payment <-> bank txn
    ap_invoice_entries: list[str] = field(default_factory=list)
    payroll_journals: list[str] = field(default_factory=list)
    _je: int = 0
    _bt: int = 0

    def post(self, day: date, entity: str, source: str, reference: str,
             description: str, lines: list[tuple[str, str, float, float]]) -> str:
        """Post a balanced journal entry. lines = (account, cost_center, debit, credit)."""
        self._je += 1
        entry_id = f"JE-{self._je:06d}"
        self.gl[entry_id] = {
            "posting_date": day, "entity": entity, "source": source,
            "reference": reference, "description": description,
            "lines": [list(line) for line in lines],
        }
        return entry_id

    def bank_txn(self, day: date, entity: str, amount: float, counterparty: str,
                 reference: str, description: str) -> str:
        self._bt += 1
        txn_id = f"BT-{self._bt:06d}"
        self.bank[txn_id] = {
            "txn_id": txn_id, "booking_date": day, "entity": entity, "amount": r2(amount),
            "counterparty": counterparty, "reference": reference, "description": description,
        }
        return txn_id


# ---------------------------------------------------------------- master data


def build_employees(cfg: dict, rng: np.random.Generator, fakers: dict[str, Faker]) -> pd.DataFrame:
    pay = cfg["payroll"]
    rows: list[dict] = []

    def add(entity: str, cc: str, actual: str, planned: str) -> None:
        lo, hi = pay["monthly_salary"][cc]
        salary = rng.uniform(lo, hi) * (pay["ee_salary_factor"] if entity == "EE01" else 1)
        salary = round(salary / 10) * 10
        wlo, whi = pay["withholding_rate"][entity]
        position = (salary - lo) / max(hi - lo, 1)
        rows.append({
            "employee_id": f"E{len(rows) + 1:04d}",
            "name": fakers[entity].name(),
            "entity": entity,
            "cost_center": cc,
            "monthly_salary": float(salary),
            "withholding_rate": round(wlo + (whi - wlo) * min(max(position, 0), 1), 3),
            "start_month": actual,
            "planned_start_month": planned,
        })

    for entity, ccs in pay["opening_headcount"].items():
        for cc, count in ccs.items():
            for _ in range(count):
                start = f"{rng.integers(2021, 2026)}-{rng.integers(1, 13):02d}"
                start = min(start, "2025-11")
                add(entity, cc, start, start)

    for h in pay["hires_plan"]:
        for _ in range(h["count"]):
            add(h["entity"], h["cost_center"], h["month"], h["month"])

    eh = cfg["business_variances"]["early_hires"]
    for _ in range(eh["count"]):
        add(eh["entity"], eh["cost_center"], eh["actual_month"], eh["planned_month"])

    return pd.DataFrame(rows)


def build_customers(cfg: dict, rng: np.random.Generator, fakers: dict[str, Faker]) -> pd.DataFrame:
    rev = cfg["revenue"]
    bv = cfg["business_variances"]
    n = rev["customers"]
    ids = [f"C{i:03d}" for i in range(1, n + 1)]
    protected = {bv["usage_surge"]["customer"], bv["delayed_go_live"]["customer"],
                 *rev["new_customers"].keys()}
    ee_ids = set(rng.choice([c for c in ids if c not in protected], rev["ee_customers"],
                            replace=False))
    rows = []
    used_names: set[str] = set()
    for cid in ids:
        entity = "EE01" if cid in ee_ids else "FI01"
        name = fakers[entity].company()
        while name in used_names:
            name = fakers[entity].company()
        used_names.add(name)
        start = rev["new_customers"].get(cid, "2024-01")
        planned = start
        if cid == bv["delayed_go_live"]["customer"]:
            delayed = bv["delayed_go_live"]
            start, planned = delayed["actual_month"], delayed["planned_month"]
        rows.append({
            "customer_id": cid,
            "name": name,
            "entity": entity,
            "subscription_fee": float(round(rng.uniform(*rev["subscription_fee"]) / 100) * 100),
            "unit_price": round(float(rng.uniform(*rev["unit_price"])), 2),
            "base_units": int(rng.uniform(*rev["base_units"])),
            "go_live_month": start,
            "planned_go_live_month": planned,
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- simulation


def simulate_payroll(books: Books, cfg: dict, months: list[str], emps: pd.DataFrame) -> None:
    pay = cfg["payroll"]
    last = months[-1]
    for month in months:
        for entity in ("FI01", "EE01"):
            active = emps[(emps.entity == entity) & (emps.start_month <= month)]
            if active.empty:
                continue
            run_id = f"PR-{month}-{entity}"
            social_rate = pay["employer_social_rate"][entity]
            by_cc: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
            for e in active.itertuples():
                gross = e.monthly_salary
                tax = r2(gross * e.withholding_rate)
                social = r2(gross * social_rate)
                net = r2(gross - tax)
                books.payroll.append({
                    "run_id": run_id, "period": month, "entity": entity,
                    "employee_id": e.employee_id, "cost_center": e.cost_center,
                    "gross": gross, "withholding_tax": tax, "employer_social": social,
                    "net_pay": net, "pay_date": month_end(month),
                })
                acc = by_cc[e.cost_center]
                acc[0] += gross
                acc[1] += tax
                acc[2] += social
                acc[3] += net

            tot_tax = r2(sum(v[1] for v in by_cc.values()))
            tot_social = r2(sum(v[2] for v in by_cc.values()))
            tot_net = r2(sum(v[3] for v in by_cc.values()))
            lines: list[tuple[str, str, float, float]] = []
            for cc, (gross, _, social, _) in sorted(by_cc.items()):
                lines.append(("5000", cc, r2(gross), 0.0))
                lines.append(("5100", cc, r2(social), 0.0))
            lines += [("2930", "", 0.0, tot_tax), ("2960", "", 0.0, tot_net),
                      ("2940", "", 0.0, tot_social)]
            pay_day = month_end(month)
            je = books.post(pay_day, entity, "PAYROLL", run_id, f"Payroll {month}", lines)
            books.payroll_journals.append(je)

            books.post(pay_day, entity, "BANK", run_id, f"Net salaries {month}",
                       [("2960", "", tot_net, 0.0), ("1910", "", 0.0, tot_net)])
            books.bank_txn(pay_day, entity, -tot_net, f"Salaries {entity}", run_id,
                           f"Salary payments {month}")

            if month < last:  # taxes for the last month are paid after the period
                tax_day = month_day(next_month(month), pay["tax_payment_day"])
                ref = f"TAX-{month}-{entity}"
                books.post(tax_day, entity, "BANK", ref, f"Payroll taxes {month}",
                           [("2930", "", tot_tax, 0.0), ("2940", "", tot_social, 0.0),
                            ("1910", "", 0.0, r2(tot_tax + tot_social))])
                books.bank_txn(tax_day, entity, -(tot_tax + tot_social), TAX_AUTHORITY[entity],
                               ref, f"Withholding and social costs {month}")


def simulate_revenue(books: Books, cfg: dict, months: list[str], customers: pd.DataFrame,
                     rng: np.random.Generator) -> None:
    rev = cfg["revenue"]
    surge = cfg["business_variances"]["usage_surge"]
    period_end = month_end(months[-1])
    seq = defaultdict(int)
    for idx, month in enumerate(months):
        for c in customers.itertuples():
            if c.go_live_month > month:
                continue
            units = c.base_units * (1 + rev["monthly_usage_growth"]) ** idx
            units *= rng.normal(1, rev["usage_noise"])
            if c.customer_id == surge["customer"] and month >= surge["from_month"]:
                units *= surge["factor"]
            units = int(round(units))
            usage_amount = r2(units * c.unit_price)
            books.usage.append({
                "period": month, "customer_id": c.customer_id, "entity": c.entity,
                "units": units, "unit_price": c.unit_price, "amount": usage_amount,
            })

            seq[c.entity] += 1
            inv_id = f"INV-{c.entity}-{seq[c.entity]:05d}"
            inv_day = month_end(month)
            due = inv_day + timedelta(days=rev["payment_terms_days"])
            total = r2(c.subscription_fee + usage_amount)
            books.ar_invoices.append({
                "invoice_id": inv_id, "entity": c.entity, "customer_id": c.customer_id,
                "period": month, "invoice_date": inv_day, "due_date": due,
                "subscription_amount": c.subscription_fee, "usage_amount": usage_amount,
                "total_amount": total,
            })
            books.post(inv_day, c.entity, "AR", inv_id, f"Invoice {c.name}", [
                ("1700", "", total, 0.0),
                ("3000", "", 0.0, c.subscription_fee),
                ("3010", "", 0.0, usage_amount),
            ])

            paid = due + timedelta(days=int(rng.integers(*rev["payment_delay_days"])))
            if paid <= period_end:
                books.post(paid, c.entity, "BANK", inv_id, f"Payment {c.name}",
                           [("1910", "", total, 0.0), ("1700", "", 0.0, total)])
                books.bank_txn(paid, c.entity, total, c.name, inv_id, "Customer payment")


def vendor_invoice_count(v: dict, rng: np.random.Generator) -> int:
    if v["frequency"] == "monthly":
        return 1
    if v["frequency"] == "poisson":
        return int(rng.poisson(v["count"]))
    return int(rng.random() < v["probability"])


def simulate_vendors(books: Books, cfg: dict, months: list[str], rng: np.random.Generator) -> None:
    spike = cfg["business_variances"]["gpu_spike"]
    period_end = month_end(months[-1])
    seq = defaultdict(int)
    for month in months:
        for v in cfg["vendors"]:
            for _ in range(vendor_invoice_count(v, rng)):
                amount = max(50.0, rng.normal(v["mean"], v["sd"]))
                if v["code"] == spike["vendor"] and month >= spike["from_month"]:
                    amount *= spike["factor"]
                amount = r2(amount)
                day = 1 if v["sd"] == 0 else int(rng.integers(1, 29))
                inv_day = month_day(month, day)
                seq[v["code"]] += 1
                inv_no = f"{v['code']}-{seq[v['code']]:05d}"
                je = books.post(inv_day, v["entity"], "AP", inv_no, v["name"], [
                    (v["account"], v["cost_center"], amount, 0.0),
                    ("2870", "", 0.0, amount),
                ])
                books.ap_invoice_entries.append(je)

                due = inv_day + timedelta(days=v["terms"])
                if due <= period_end:
                    pje = books.post(due, v["entity"], "BANK", inv_no, f"Payment {v['name']}",
                                     [("2870", "", amount, 0.0), ("1910", "", 0.0, amount)])
                    bt = books.bank_txn(due, v["entity"], -amount, v["name"], inv_no,
                                        "Vendor payment")
                    books.ap_payments.append({"gl_entry": pje, "bank_txn": bt, "date": due,
                                              "reference": inv_no, "amount": amount})


def simulate_bank_fees(books: Books, cfg: dict, months: list[str],
                       rng: np.random.Generator) -> None:
    fee_cfg = cfg["bank_fee"]
    for month in months:
        for entity in ("FI01", "EE01"):
            fee = r2(max(20.0, rng.normal(fee_cfg["mean"], fee_cfg["sd"])))
            ref = f"FEE-{month}-{entity}"
            day = month_end(month)
            books.post(day, entity, "BANK", ref, f"Bank fees {month}",
                       [("6900", "GA", fee, 0.0), ("1910", "", 0.0, fee)])
            books.bank_txn(day, entity, -fee, "Bank service fee", ref, f"Account fees {month}")


# ---------------------------------------------------------------- budget


def build_budget(cfg: dict, months: list[str], emps: pd.DataFrame,
                 customers: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The plan: planned hires and go-lives, base usage, average vendor spend, no surprises.

    Returns the account-level budget and the customer-level revenue plan behind it.
    """
    pay, rev = cfg["payroll"], cfg["revenue"]
    budget: dict[tuple[str, str, str, str], float] = defaultdict(float)
    revenue_plan: list[dict] = []

    for month in months:
        planned = emps[emps.planned_start_month <= month]
        for e in planned.itertuples():
            budget[(month, e.entity, "5000", e.cost_center)] += e.monthly_salary
            budget[(month, e.entity, "5100", e.cost_center)] += (
                e.monthly_salary * pay["employer_social_rate"][e.entity])

    for idx, month in enumerate(months):
        for c in customers.itertuples():
            if c.planned_go_live_month > month:
                continue
            units = c.base_units * (1 + rev["monthly_usage_growth"]) ** idx
            budget[(month, c.entity, "3000", "")] += c.subscription_fee
            budget[(month, c.entity, "3010", "")] += units * c.unit_price
            revenue_plan.append({"period": month, "entity": c.entity,
                                 "customer_id": c.customer_id,
                                 "planned_subscription": c.subscription_fee,
                                 "planned_usage": r2(units * c.unit_price)})

        for v in cfg["vendors"]:
            if v["frequency"] == "monthly":
                expected = v["mean"]
            elif v["frequency"] == "poisson":
                expected = v["count"] * v["mean"]
            else:
                expected = v["probability"] * v["mean"]
            budget[(month, v["entity"], v["account"], v["cost_center"])] += expected

        for entity in ("FI01", "EE01"):
            budget[(month, entity, "6900", "GA")] += cfg["bank_fee"]["mean"]

    rows = []
    for (month, entity, account, cc), amount in sorted(budget.items()):
        step = 10 if account == "6900" else 100   # plans are round numbers
        rows.append({"period": month, "entity": entity, "account": account,
                     "cost_center": cc, "amount": float(int(amount / step + 0.5) * step)})
    return pd.DataFrame(rows), pd.DataFrame(revenue_plan)


# ---------------------------------------------------------------- planted errors


def plant_errors(books: Books, cfg: dict, months: list[str],
                 rng: np.random.Generator) -> pd.DataFrame:
    counts = cfg["planted_errors"]
    period_end = month_end(months[-1])
    manifest: list[dict] = []
    used_refs: set[str] = set()

    def record(error_type: str, table: str, record_id: str, reference: str,
               amount: float, description: str) -> None:
        manifest.append({
            "error_id": f"ERR-{len(manifest) + 1:03d}", "error_type": error_type,
            "source_table": table, "record_id": record_id, "reference": reference,
            "amount": r2(amount), "description": description,
        })

    # 1. Duplicates: a vendor invoice posted twice in the GL.
    candidates = [je for je in books.ap_invoice_entries
                  if books.gl[je]["reference"] not in used_refs]
    for je in rng.choice(candidates, counts["duplicate"], replace=False):
        orig = books.gl[je]
        dup_day = min(orig["posting_date"] + timedelta(days=int(rng.integers(0, 4))), period_end)
        new_je = books.post(dup_day, orig["entity"], "AP", orig["reference"],
                            orig["description"], [list(x) for x in orig["lines"]])
        amount = orig["lines"][0][2]
        used_refs.add(orig["reference"])
        record("duplicate", "gl", new_je, orig["reference"], amount,
               f"Invoice {orig['reference']} from {orig['description']} posted twice")

    # 2. Timing: GL payment late in the month, bank books it in the next month.
    last_month = months[-1]
    # The bank date lands 1-5 days after the GL date and always in the next month.
    def days_to_month_end(d: date) -> int:
        return (month_end(d.strftime("%Y-%m")) - d).days

    timing_pool = [p for p in books.ap_payments
                   if days_to_month_end(p["date"]) <= 3
                   and p["date"].strftime("%Y-%m") < last_month
                   and p["reference"] not in used_refs]
    for i in rng.choice(len(timing_pool), counts["timing"], replace=False):
        p = timing_pool[i]
        shift = int(rng.integers(days_to_month_end(p["date"]) + 1, 6))
        new_day = p["date"] + timedelta(days=shift)
        books.bank[p["bank_txn"]]["booking_date"] = new_day
        used_refs.add(p["reference"])
        record("timing", "bank", p["bank_txn"], p["reference"], p["amount"],
               f"GL paid {p['date']}, bank booked {new_day} (next month)")

    # 3. Missing: 4 bank items with no GL entry, 3 GL payments with no bank item.
    miss_pool = [p for p in books.ap_payments if p["reference"] not in used_refs]
    picks = [miss_pool[i] for i in rng.choice(len(miss_pool), counts["missing"], replace=False)]
    n_bank_only = (counts["missing"] + 1) // 2
    for p in picks[:n_bank_only]:
        del books.gl[p["gl_entry"]]
        used_refs.add(p["reference"])
        record("missing", "bank", p["bank_txn"], p["reference"], p["amount"],
               "Bank payment with no matching GL entry")
    for p in picks[n_bank_only:]:
        del books.bank[p["bank_txn"]]
        used_refs.add(p["reference"])
        record("missing", "gl", p["gl_entry"], p["reference"], p["amount"],
               "GL payment with no matching bank transaction")

    # 4. Rounding: GL employer social costs differ from payroll by 0.01-0.10.
    pairs = [(je, i) for je in books.payroll_journals
             for i, line in enumerate(books.gl[je]["lines"]) if line[0] == "5100"]
    for k in rng.choice(len(pairs), counts["rounding"], replace=False):
        je, i = pairs[k]
        entry = books.gl[je]
        delta = r2(int(rng.integers(1, 11)) / 100 * (1 if rng.random() < 0.5 else -1))
        line = entry["lines"][i]
        line[2] = r2(line[2] + delta)
        social_payable = next(x for x in entry["lines"] if x[0] == "2940")
        social_payable[3] = r2(social_payable[3] + delta)
        record("rounding", "gl", je, f"{entry['reference']}/{line[1]}", delta,
               f"Employer social costs for {line[1]} differ from payroll by {delta:+.2f}")

    return pd.DataFrame(manifest)


# ---------------------------------------------------------------- output


def gl_to_frame(books: Books) -> pd.DataFrame:
    rows = []
    for entry_id, e in books.gl.items():
        for n, (account, cc, debit, credit) in enumerate(e["lines"], start=1):
            rows.append({
                "entry_id": entry_id, "line_no": n, "posting_date": e["posting_date"],
                "period": e["posting_date"].strftime("%Y-%m"), "entity": e["entity"],
                "account": account, "cost_center": cc, "debit": r2(debit), "credit": r2(credit),
                "reference": e["reference"], "description": e["description"], "source": e["source"],
            })
    return pd.DataFrame(rows).sort_values(["posting_date", "entry_id", "line_no"])


def validate(gl: pd.DataFrame, manifest: pd.DataFrame, cfg: dict) -> None:
    sums = gl.groupby("entry_id")[["debit", "credit"]].sum().round(2)
    unbalanced = sums[sums.debit != sums.credit]
    assert unbalanced.empty, f"Unbalanced entries: {list(unbalanced.index)[:5]}"
    expected = cfg["planted_errors"]
    found = manifest.error_type.value_counts().to_dict()
    assert found == expected, f"Planted errors {found} != config {expected}"
    assert len(manifest) == sum(expected.values())


def main() -> None:
    cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    seed = cfg["seed"]
    rng = np.random.default_rng(seed)
    random.seed(seed)
    fakers = {}
    for ent in cfg["entities"]:
        fk = Faker(ent["locale"])
        fk.seed_instance(seed)
        fakers[ent["code"]] = fk

    months = month_range(cfg["period"]["first_month"], cfg["period"]["last_month"])
    employees = build_employees(cfg, rng, fakers)
    customers = build_customers(cfg, rng, fakers)

    books = Books()
    simulate_payroll(books, cfg, months, employees)
    simulate_revenue(books, cfg, months, customers, rng)
    simulate_vendors(books, cfg, months, rng)
    simulate_bank_fees(books, cfg, months, rng)
    budget, revenue_plan = build_budget(cfg, months, employees, customers)
    manifest = plant_errors(books, cfg, months, rng)

    gl = gl_to_frame(books)
    validate(gl, manifest, cfg)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    vendor_cols = ["code", "name", "entity", "account", "cost_center", "terms"]
    vendors = pd.DataFrame(cfg["vendors"])[vendor_cols].rename(
        columns={"code": "vendor_code", "terms": "payment_terms_days"})
    bank = pd.DataFrame(books.bank.values()).sort_values(["booking_date", "txn_id"])
    outputs = {
        "entities": pd.DataFrame(cfg["entities"]).drop(columns="locale"),
        "cost_centers": pd.DataFrame(cfg["cost_centers"]),
        "accounts": pd.DataFrame(cfg["accounts"]),
        "employees": employees,
        "customers": customers,
        "vendors": vendors,
        "gl": gl,
        "bank": bank,
        "payroll": pd.DataFrame(books.payroll),
        "ar_invoices": pd.DataFrame(books.ar_invoices),
        "usage": pd.DataFrame(books.usage),
        "budget": budget,
        "revenue_plan": revenue_plan,
        "errors_manifest": manifest,
    }
    for name, df in outputs.items():
        df.to_csv(OUT_DIR / f"{name}.csv", index=False)

    print(f"Generated {sum(len(d) for d in outputs.values()):,} rows in {OUT_DIR}")
    for name, df in outputs.items():
        print(f"  {name + '.csv':<22}{len(df):>7,}")
    pl = gl[gl.account >= "3000"].assign(net=lambda d: d.credit - d.debit)
    revenue = pl[pl.account < "4000"].net.sum()
    costs = -pl[pl.account >= "4000"].net.sum()
    print(f"Revenue {revenue:,.0f} | Costs {costs:,.0f} | Result {revenue - costs:,.0f} EUR")
    print(f"Checks passed: all {gl.entry_id.nunique():,} journals balance, "
          f"{len(manifest)} errors planted {manifest.error_type.value_counts().to_dict()}")


if __name__ == "__main__":
    main()
