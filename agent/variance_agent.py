"""Variance agent: explains material budget-vs-actual variances with cited sources.

Flow for one variance line:
  1. Code picks the variance and its numbers from the warehouse (the AI never
     calculates them).
  2. Claude investigates with the four read-only tools.
  3. Claude submits a structured explanation (summary, drivers, source IDs).
  4. The validator checks every ID and amount against what the tools returned.
     If it finds problems, Claude gets them back once to correct the answer;
     anything still unverifiable is blocked before a human sees it.
  5. The result is cached as JSON (for the free demo) and stored in the
     warehouse with status pending_review for the approval gate.

Run:  python -m agent.variance_agent              # uses cache where available
      python -m agent.variance_agent --refresh    # calls Claude for every line
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
from dotenv import load_dotenv

from agent.tools import TOOL_SPECS, ToolRunner
from agent.validator import validate
from pipeline.paths import ROOT, WAREHOUSE

load_dotenv(ROOT / ".env")

PROMPT_PATH = Path(__file__).parent / "prompts" / "variance.md"
CACHE_DIR = Path(__file__).parent / "cache"
PROMPT_VERSION = "variance-v2"
DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_TURNS = 8
MAX_REPAIRS = 1  # one chance to fix what the validator found
MIN_ABS_VARIANCE = 5000.0
MIN_PCT_VARIANCE = 0.025

SUBMIT_TOOL = {
    "name": "submit_explanation",
    "description": "Submit the final explanation. Call exactly once, after investigating.",
    "input_schema": {
        "type": "object",
        "properties": {
            "summary": {"type": "string",
                        "description": "One or two sentences a CFO can read in ten seconds."},
            "drivers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "description": {"type": "string"},
                        "amount": {"type": "number",
                                   "description": "An amount copied from a tool result."},
                        "source_ids": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["description", "source_ids"],
                },
            },
            "nature": {"type": "string", "enum": ["one-off", "timing", "ongoing", "unclear"]},
            "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
            "suggested_action": {"type": "string"},
        },
        "required": ["summary", "drivers", "nature", "confidence"],
    },
}


# ---------------------------------------------------------------- variance selection


def material_variances(con: duckdb.DuckDBPyConnection, period: str) -> list[dict]:
    """Variance lines big enough to explain: at least 5,000 EUR and 2.5 % of budget."""
    sql = """
        select 'BVA|' || v.period || '|' || v.entity_code || '|' || v.account_code || '|'
                   || v.cost_center_code as variance_id,
               v.period, v.entity_code, v.account_code, a.account_name, v.cost_center_code,
               c.cost_center_name, round(v.actual, 2) as actual, round(v.budget, 2) as budget,
               round(v.variance, 2) as variance, v.variance_pct, v.is_favourable
        from marts.fct_budget_vs_actual v
        join marts.dim_account a using (account_code)
        join marts.dim_cost_center c using (cost_center_code)
        where v.period = ? and abs(v.variance) >= ?
          and (v.budget = 0 or abs(v.variance_pct) >= ?)
        order by abs(v.variance) desc
    """
    cur = con.execute(sql, [period, MIN_ABS_VARIANCE, MIN_PCT_VARIANCE])
    cols = [c[0] for c in cur.description]
    return [{k: (float(v) if hasattr(v, "is_finite") else v) for k, v in zip(cols, r, strict=True)}
            for r in cur.fetchall()]


def _user_message(line: dict) -> str:
    direction = "favourable" if line["is_favourable"] else "unfavourable"
    return (
        f"Explain this variance for the {line['period']} close.\n\n"
        f"- Variance ID: {line['variance_id']}\n"
        f"- Entity: {line['entity_code']}\n"
        f"- Account: {line['account_code']} {line['account_name']}\n"
        f"- Cost center: {line['cost_center_code']} {line['cost_center_name']}\n"
        f"- Actual: {line['actual']:.2f} EUR\n"
        f"- Budget: {line['budget']:.2f} EUR\n"
        f"- Variance: {line['variance']:.2f} EUR ({direction})\n"
    )


# ---------------------------------------------------------------- the agent loop


def explain_variance(con: duckdb.DuckDBPyConnection, line: dict, client: Any = None,
                     model: str | None = None) -> dict:
    """Run the tool-use loop for one variance line and return a validated result."""
    if client is None:
        import anthropic  # imported here so tests and demo mode need no API key
        client = anthropic.Anthropic()
    model = model or os.getenv("CLAUDE_MODEL", DEFAULT_MODEL)
    runner = ToolRunner(con)
    system = PROMPT_PATH.read_text(encoding="utf-8")
    messages: list[dict] = [{"role": "user", "content": _user_message(line)}]
    submitted: dict | None = None
    issues: list[str] = []
    repairs: list[list[str]] = []  # validator findings that Claude was asked to fix
    tokens = {"input": 0, "output": 0}

    # The variance line itself is a legitimate source: its ID and numbers came from code.
    def check(explanation: dict) -> list[str]:
        ids = runner.seen_ids | {line["variance_id"]}
        numbers = runner.seen_numbers | {round(float(line[k]), 2)
                                         for k in ("actual", "budget", "variance")}
        return validate(explanation, ids, numbers)

    for _ in range(MAX_TURNS):
        response = client.messages.create(
            model=model, max_tokens=2000, system=system,
            tools=[*TOOL_SPECS, SUBMIT_TOOL], messages=messages,
        )
        tokens["input"] += response.usage.input_tokens
        tokens["output"] += response.usage.output_tokens
        messages.append({"role": "assistant", "content": response.content})

        results = []
        done = False
        for block in response.content:
            if block.type != "tool_use":
                continue
            if block.name == "submit_explanation":
                submitted = dict(block.input)
                issues = check(submitted)
                if issues and len(repairs) < MAX_REPAIRS:
                    repairs.append(issues)
                    content = ("The validator rejected this explanation:\n- "
                               + "\n- ".join(issues)
                               + "\nFix only these problems, using figures exactly as the "
                                 "tools returned them, and call submit_explanation again.")
                else:
                    content = "Explanation received."
                    done = True
            else:
                content = runner.run(block.name, dict(block.input))
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": content})
        if done or not results:
            break
        messages.append({"role": "user", "content": results})

    if submitted is None:
        issues = ["Agent stopped without submitting an explanation"]
        submitted = {"summary": "", "drivers": [], "nature": "unclear", "confidence": "low"}

    return {
        "output_id": f"AGT|{line['variance_id']}",
        **{k: line[k] for k in ("variance_id", "period", "entity_code", "account_code",
                                "account_name", "cost_center_code", "actual", "budget",
                                "variance", "variance_pct", "is_favourable")},
        "summary": submitted.get("summary", ""),
        "drivers": submitted.get("drivers", []),
        "nature": submitted.get("nature", "unclear"),
        "confidence": submitted.get("confidence", "low"),
        "suggested_action": submitted.get("suggested_action", ""),
        "validation_status": "validated" if not issues else "rejected",
        "validation_issues": issues,
        "repair_attempts": repairs,
        "tool_calls": runner.calls,
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "tokens": tokens,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


# ---------------------------------------------------------------- cache and storage


def cache_path(variance_id: str) -> Path:
    return CACHE_DIR / (variance_id.replace("|", "_") + ".json")


def load_cached(variance_id: str) -> dict | None:
    path = cache_path(variance_id)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def save_cache(result: dict) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path(result["variance_id"]).write_text(json.dumps(result, indent=2), encoding="utf-8")


def store_outputs(con: duckdb.DuckDBPyConnection, results: list[dict]) -> None:
    """Write agent outputs to the warehouse. Validated ones wait for human review."""
    con.execute("CREATE SCHEMA IF NOT EXISTS agent")
    con.execute("""
        CREATE TABLE IF NOT EXISTS agent.outputs (
            output_id VARCHAR PRIMARY KEY, variance_id VARCHAR, period VARCHAR,
            entity_code VARCHAR, account_code VARCHAR, cost_center_code VARCHAR,
            actual DOUBLE, budget DOUBLE, variance DOUBLE, summary VARCHAR,
            drivers_json VARCHAR, nature VARCHAR, confidence VARCHAR,
            validation_status VARCHAR, validation_issues_json VARCHAR,
            tool_calls_json VARCHAR, model VARCHAR, prompt_version VARCHAR,
            generated_at VARCHAR, review_status VARCHAR
        )""")
    con.execute("ALTER TABLE agent.outputs ADD COLUMN IF NOT EXISTS suggested_action VARCHAR")
    con.execute("ALTER TABLE agent.outputs ADD COLUMN IF NOT EXISTS repair_attempts_json VARCHAR")
    for r in results:
        review = "pending_review" if r["validation_status"] == "validated" else "blocked"
        con.execute("DELETE FROM agent.outputs WHERE output_id = ?", [r["output_id"]])
        con.execute(
            "INSERT INTO agent.outputs (output_id, variance_id, period, entity_code, "
            "account_code, cost_center_code, actual, budget, variance, summary, drivers_json, "
            "nature, confidence, validation_status, validation_issues_json, tool_calls_json, "
            "model, prompt_version, generated_at, review_status, suggested_action, "
            "repair_attempts_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [r["output_id"], r["variance_id"], r["period"], r["entity_code"], r["account_code"],
             r["cost_center_code"], r["actual"], r["budget"], r["variance"], r["summary"],
             json.dumps(r["drivers"]), r["nature"], r["confidence"], r["validation_status"],
             json.dumps(r["validation_issues"]), json.dumps(r["tool_calls"]), r["model"],
             r["prompt_version"], r["generated_at"], review, r.get("suggested_action", ""),
             json.dumps(r.get("repair_attempts", []))],
        )


# ---------------------------------------------------------------- command line


def main() -> None:
    parser = argparse.ArgumentParser(description="Explain material variances with Claude.")
    parser.add_argument("--period", default="2026-11")
    parser.add_argument("--refresh", action="store_true",
                        help="call Claude even when a cached explanation exists")
    args = parser.parse_args()

    results = []
    with duckdb.connect(str(WAREHOUSE), read_only=True) as con:  # the agent can only read
        lines = material_variances(con, args.period)
        print(f"{len(lines)} material variances in {args.period}")
        for line in lines:
            cached = None if args.refresh else load_cached(line["variance_id"])
            if cached:
                result, source = cached, "cache"
            else:
                if not os.getenv("ANTHROPIC_API_KEY"):
                    raise SystemExit("ANTHROPIC_API_KEY is not set in .env")
                result, source = explain_variance(con, line), "claude"
                save_cache(result)
            results.append(result)
            fixed = " after 1 repair" if result.get("repair_attempts") else ""
            print(f"  {line['variance_id']:<30} {line['variance']:>12,.2f}  "
                  f"{result['validation_status']}{fixed} ({source})")
            for issue in result["validation_issues"]:
                print(f"      ! {issue}")

    with duckdb.connect(str(WAREHOUSE)) as con:
        store_outputs(con, results)
    ok = sum(r["validation_status"] == "validated" for r in results)
    print(f"{ok}/{len(results)} explanations validated, stored in agent.outputs")


if __name__ == "__main__":
    main()
