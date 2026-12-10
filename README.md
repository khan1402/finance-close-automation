# Finance Close Automation

[![CI](https://github.com/khan1402/finance-close-automation/actions/workflows/ci.yml/badge.svg)](https://github.com/khan1402/finance-close-automation/actions/workflows/ci.yml)

Month-end close for a two-entity AI company, automated end to end: data pipeline, reconciliation, AI variance explanations that are checked before anyone sees them, a human approval gate, an append-only audit trail, and a CFO report in Power BI.

**Live demo:** [finance-close-automation.streamlit.app](https://finance-close-automation.streamlit.app) · Runs on synthetic data for a fictional company (Aurora Demo Oy, Finland and Aurora Demo OÜ, Estonia).

![Executive summary](bi/screenshots/01_executive_summary.png)

## What it does

| Step | What happens | Built with |
|---|---|---|
| 1. Data | 12 months of GL, bank, payroll, invoices, usage and budget for 2 entities (8,500+ rows), with **25 planted errors** and 4 real business variances | Python, Faker |
| 2. Warehouse | Raw files loaded and modelled into a star schema; **51 dbt models and data tests** (journals balance, trial balance is zero, keys unique, relationships hold) | DuckDB, dbt |
| 3. Reconciliation | Bank ↔ GL matching, duplicate invoice detection, payroll ↔ GL check. Catches **25 of 25** planted errors with no false positives | Python, pandas |
| 4. Variance explanations | Claude investigates each material budget variance through **4 read-only SQL tools** and writes a CFO-style explanation with sources | Anthropic API (tool use) |
| 5. Validation | Every ID and figure in an explanation is checked against what the tools returned. One repair attempt, otherwise the explanation is blocked | Python |
| 6. Approval gate | Nothing reaches the ledger or the close pack without a named person approving it. Correcting journals are proposed by code, never by AI | Python, DuckDB |
| 7. Audit trail | Every action recorded with who, when, before and after status, and reason. Append-only | DuckDB |
| 8. Review app | Exceptions, variance review and audit trail in a web app | Streamlit, Plotly |
| 9. CFO report | 4-page report: executive summary, P&L variance with drill-down, headcount and cost, close health | Power BI, DAX |

## Architecture

```mermaid
flowchart LR
    A[Synthetic data<br/>generator] --> B[(DuckDB<br/>raw)]
    B --> C[dbt<br/>staging + marts<br/>51 tests]
    C --> D[Reconciliation<br/>rules]
    C --> E[Variance agent<br/>Claude + 4 SQL tools]
    E --> F[Validator<br/>IDs and figures]
    D --> G[Review queue]
    F --> G
    G --> H{Human approval}
    H -->|approve / post| I[Posted journals]
    H --> J[(Audit log)]
    G --> K[Streamlit app]
    C --> L[Power BI report]
    G --> L
```

## Controls

The design rule: **AI explains, code calculates, people decide.**

- Headline numbers come from SQL, never from the model.
- The agent can only read data, through 4 fixed SQL tools. It cannot write to any table.
- Every source ID and every figure the agent cites must appear in its tool results, or the explanation is sent back once for repair and then blocked.
- System actors (`agent`, `recon-engine`) cannot approve anything. Rejections require a reason. Edits must be a real explanation, not a note.
- Journals are posted only after approval, only if debits equal credits, and are dated in the period being closed.
- The audit log has no update or delete path.

Details: [docs/controls.md](docs/controls.md).

## Power BI report

| | |
|---|---|
| ![P&L variance](bi/screenshots/02_pl_variance.png) | ![Headcount and cost](bi/screenshots/03_headcount_cost.png) |
| ![Close health](bi/screenshots/04_close_health.png) | Measures: [bi/measures.tmdl](bi/measures.tmdl) · Build guide: [bi/README.md](bi/README.md) |

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

python scripts/generate_synthetic.py     # synthetic data (already committed)
python -m pipeline.run_close             # the whole close, from cached AI explanations
streamlit run app/Home.py                # review app on localhost:8501
pytest -q                                # 36 tests
```

To have Claude write fresh explanations, put `ANTHROPIC_API_KEY` in `.env` (see `.env.example`) and run `python -m pipeline.run_close --live`.

## Project layout

```
scripts/      synthetic data generator (config in config/company.yaml)
pipeline/     ingest, close runner, Power BI export
dbt/          staging and mart models, data tests
recon/        reconciliation rules and exception output
agent/        tools, prompt, variance agent, validator, cached explanations
controls/     approval state machine, journal proposals, audit log
app/          Streamlit review app
bi/           Power BI report, theme, measures, screenshots
tests/        reconciliation, agent citation, approval and export tests
```

## Tests

- **Reconciliation:** every planted error is found, in the right category, and nothing else.
- **Agent:** explanations with invented IDs or figures are blocked; a fixed explanation passes after one repair.
- **Approval:** nothing posts without approval, system actors cannot approve, rejected items stay rejected, posted journals balance, every action is audited.
- **dbt:** journals balance, trial balance nets to zero, keys are unique, relationships hold.

CI runs lint, the full close and all tests on every push.
