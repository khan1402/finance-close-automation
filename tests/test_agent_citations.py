"""The agent's output is only trusted if every cited source and number is real.

These tests use a fake Claude client, so they run in CI without an API key.
The fake reads the real tool results from the conversation, exactly like the
real model would, and then submits an explanation.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from agent.tools import ToolRunner
from agent.validator import validate
from agent.variance_agent import explain_variance, material_variances

PERIOD = "2026-11"


# ---------------------------------------------------------------- fake Claude


def _block(**kw):
    return SimpleNamespace(**kw)


def _response(*blocks):
    return SimpleNamespace(content=list(blocks),
                           usage=SimpleNamespace(input_tokens=100, output_tokens=50))


class FakeClaude:
    """Calls get_gl_detail, then submits an explanation built from its result.

    honest=True: grounded answer. honest=False: invented source and amount.
    fix_on_retry=True: invented first, then grounded once the validator objects.
    """

    def __init__(self, honest: bool = True, fix_on_retry: bool = False):
        self.honest = honest
        self.fix_on_retry = fix_on_retry
        self.gl_result: dict | None = None
        self.messages = self

    def create(self, *, messages, **_):
        if len(messages) == 1:
            line = messages[0]["content"]
            account = line.split("Account: ")[1].split()[0]
            cost_center = line.split("Cost center: ")[1].split()[0]
            return _response(_block(type="tool_use", id="t1", name="get_gl_detail", input={
                "account_code": account, "period": PERIOD, "entity_code": "FI01",
                "cost_center_code": cost_center}))
        last = messages[-1]["content"][0]["content"]
        retry = last.startswith("The validator rejected")
        if not retry:
            self.gl_result = json.loads(last)
        top = self.gl_result["rows"][0]
        if self.honest or (retry and self.fix_on_retry):
            driver = {"description": f"{top['counterparty']} costs rose to "
                                     f"{top['amount']:,.2f} EUR.",
                      "amount": top["amount"], "source_ids": top["entry_ids"]}
        else:
            driver = {"description": "A new vendor charged 12,345.00 EUR.",
                      "amount": 12345.0, "source_ids": ["JE-999999"]}
        return _response(_block(type="tool_use", id="t2", name="submit_explanation", input={
            "summary": "Cloud costs are above budget.", "drivers": [driver],
            "nature": "ongoing", "confidence": "high"}))


@pytest.fixture(scope="module")
def cloud_line(warehouse):
    lines = material_variances(warehouse, PERIOD)
    return next(x for x in lines if x["account_code"] == "4000")


# ---------------------------------------------------------------- agent loop


def test_material_variances_found(warehouse):
    accounts = {x["account_code"] for x in material_variances(warehouse, PERIOD)}
    assert {"4000", "3000", "3010", "5000"} <= accounts


def test_honest_explanation_is_validated(warehouse, cloud_line):
    result = explain_variance(warehouse, cloud_line, client=FakeClaude(honest=True), model="fake")
    assert result["validation_status"] == "validated", result["validation_issues"]
    assert result["tool_calls"][0]["tool"] == "get_gl_detail"
    assert result["variance"] == cloud_line["variance"]  # headline number comes from code


def test_invented_sources_and_amounts_are_rejected(warehouse, cloud_line):
    result = explain_variance(warehouse, cloud_line, client=FakeClaude(honest=False), model="fake")
    assert result["validation_status"] == "rejected"
    issues = " ".join(result["validation_issues"])
    assert "JE-999999" in issues
    assert "12345" in issues.replace(",", "")


def test_rejected_answer_gets_one_repair_attempt(warehouse, cloud_line):
    result = explain_variance(warehouse, cloud_line,
                              client=FakeClaude(honest=False, fix_on_retry=True), model="fake")
    assert result["validation_status"] == "validated"
    assert len(result["repair_attempts"]) == 1
    assert any("JE-999999" in i for i in result["repair_attempts"][0])


def test_repair_is_limited_to_one_attempt(warehouse, cloud_line):
    result = explain_variance(warehouse, cloud_line, client=FakeClaude(honest=False),
                              model="fake")
    assert result["validation_status"] == "rejected"
    assert len(result["repair_attempts"]) == 1


# ---------------------------------------------------------------- validator


SEEN_IDS = {"JE-000001", "PR-2026-11-FI01", "C025"}
SEEN_NUMBERS = {62755.22, 31200.0, 167721.39}


def _explanation(text: str, amount: float, sources: list[str]) -> dict:
    return {"summary": text, "drivers": [{"description": text, "amount": amount,
                                          "source_ids": sources}]}


def test_validator_accepts_grounded_explanation():
    exp = _explanation("Cloud spend was 62,755.22 EUR over budget (about EUR 62.8k).",
                       62755.22, ["JE-000001"])
    assert validate(exp, SEEN_IDS, SEEN_NUMBERS) == []


@pytest.mark.parametrize("text, amount, sources, expected", [
    ("Over budget.", 62755.22, ["JE-123456"], "JE-123456"),
    ("Over budget.", 50000.0, ["JE-000001"], "amount 50000"),
    ("Over budget by 48,000 EUR.", 62755.22, ["JE-000001"], "48,000.00"),
    ("Over budget.", 62755.22, [], "cites no sources"),
])
def test_validator_rejects_ungrounded_claims(text, amount, sources, expected):
    issues = validate(_explanation(text, amount, sources), SEEN_IDS, SEEN_NUMBERS)
    assert any(expected in i for i in issues), issues


def test_validator_ignores_account_codes():
    exp = _explanation("This affects subscription revenue (account 3000), not usage.",
                       31200.0, ["C025"])
    assert validate(exp, SEEN_IDS, SEEN_NUMBERS) == []


def test_revenue_tool_explains_account_variance(warehouse):
    result = json.loads(ToolRunner(warehouse).run(
        "get_revenue_detail", {"period": PERIOD, "entity_code": "FI01"}))
    recon = result["customer_totals_vs_account_variance"]
    for account in recon.values():  # customers explain the variance up to budget rounding
        assert abs(account["budget_rounding_difference"]) < 100


def test_tools_reject_unknown_tool(warehouse):
    runner = ToolRunner(warehouse)
    assert "Unknown tool" in runner.run("drop_table", {})
