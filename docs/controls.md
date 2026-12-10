# Controls

How the close stays trustworthy when part of the work is done by an AI model.
The principle: **AI explains, code calculates, people decide.**

## 1. Data quality (dbt)

| Test | Why it matters |
|---|---|
| Every journal balances (debits = credits) | A one-sided entry would corrupt the ledger |
| Trial balance nets to zero | Proves the books are complete for every period |
| GL lines and bank transactions are unique | Duplicates would double count |
| Every fact row links to a valid account, cost center, entity, customer | No orphan amounts outside the reports |
| Headcount cost equals payroll to the cent | The headcount view cannot drift from payroll |

The build stops if any test fails, so nothing downstream runs on bad data.

## 2. Reconciliation (code, not AI)

| Check | Rule | Exception types |
|---|---|---|
| Bank ↔ GL | Same entity, same amount, within 5 days, one-to-one | timing (across month end), missing in GL, missing in bank |
| Duplicate invoices | Same vendor invoice posted twice within 5 days | duplicate |
| Payroll ↔ GL | Per run and cost center; differences up to 1.00 are rounding | rounding, payroll mismatch |

The synthetic data generator writes an answer key of the 25 errors it planted. The key is never loaded into the warehouse. A test checks that reconciliation finds all 25, in the right category, and raises nothing else.

## 3. AI variance explanations

| Control | How |
|---|---|
| Read-only access | The agent has 4 fixed SQL tools (variance summary, GL detail, payroll detail, revenue detail). No free SQL, no writes |
| Numbers from code | The variance amount and the headline figures come from SQL. The model only explains them |
| Citations required | Every driver must cite source IDs (journal entries, invoices, employees, customers, payroll runs) |
| Validation | Every ID and every figure of 1,000 or more in the text must appear in the tool results (1.00 tolerance; 1% for rounded "16.6k" style figures) |
| One repair, then block | A failed explanation is sent back once with the validator's findings; if it fails again it is blocked and can never be approved |
| Reproducible | Model, prompt version, tool calls and repair history are stored with each explanation |
| Demo without a key | Explanations are cached, so the close and the public demo run without calling the API |

## 4. Approval gate

```
pending_review --approve--> approved --post--> posted
pending_review --reject---> rejected          (reason required)
pending_review --edit-----> pending_review    (explanations only)
blocked: failed validation, no transitions
```

- Only a named person can act. `agent` and `recon-engine` cannot approve their own work.
- Correcting journals are proposed by code from the exception type (reverse a duplicate, record a missing payment, adjust rounding). Timing differences get no journal: they clear next month.
- Posting checks that debits equal credits and dates the journal in the period being closed.
- An edit must be a real explanation (at least 40 characters, not an instruction, not unchanged). The original AI text is kept in the audit trail.

## 5. Audit trail

Every event (create, approve, reject, edit, post) is written with time, item, actor, status before and after, reason, and supporting details (source rows, model, prompt version, journal totals). The module offers no update or delete function. The Streamlit app shows and exports it.

## What a reviewer is still responsible for

The system checks that figures and sources are real. It cannot check judgement: whether an explanation is the right one, or whether an edit improved it. That responsibility stays with the approver, and the audit trail records who made each decision.
