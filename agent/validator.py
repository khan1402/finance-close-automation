"""Check an agent explanation before any human sees it.

The validator rejects an explanation if it:
  - cites a source ID that no tool returned during this run
  - states a driver amount that no tool returned (tolerance: 1 EUR)
  - writes a number in the text that no tool returned (tolerance: 1 EUR, or 1 %
    for rounded figures like "EUR 62.8k")
  - has no drivers, or a driver with no sources

Account references such as "account 3000" are codes, not amounts, and are skipped.

Code, not the model, decides whether an explanation is trustworthy.
"""

from __future__ import annotations

import re

AMOUNT_TOLERANCE = 1.0
ROUNDED_TOLERANCE = 0.01  # relative, for "62.8k" style figures
MIN_TEXT_NUMBER = 1000    # smaller numbers (days, %, headcount) are not checked

_NUMBER = re.compile(r"(?<![\w.|-])(\d{1,3}(?:[ ,]\d{3})+|\d+)(\.\d+)?\s?([kKmM])?(?![\w%])")
_YEARS = {float(y) for y in range(2020, 2031)}
_ACCOUNT_REF = re.compile(r"\b(?:account|accounts|acct)\.?\s+\d{4}\b", re.IGNORECASE)


def _numbers_in_text(text: str) -> list[tuple[float, bool]]:
    """Return (value, is_rounded) for each number in free text, skipping account codes."""
    text = _ACCOUNT_REF.sub("account", text)
    out = []
    for whole, frac, suffix in _NUMBER.findall(text):
        value = float(whole.replace(",", "").replace(" ", "") + (frac or ""))
        if suffix:
            value *= 1_000 if suffix.lower() == "k" else 1_000_000
        out.append((value, bool(suffix)))
    return out


def _matches(value: float, seen: set[float], rounded: bool) -> bool:
    for s in seen:
        target = abs(s)
        if abs(abs(value) - target) <= AMOUNT_TOLERANCE:
            return True
        if rounded and target and abs(abs(value) - target) / target <= ROUNDED_TOLERANCE:
            return True
    return False


def validate(explanation: dict, seen_ids: set[str], seen_numbers: set[float]) -> list[str]:
    """Return a list of problems. An empty list means the explanation is valid."""
    issues: list[str] = []
    drivers = explanation.get("drivers") or []
    if not explanation.get("summary"):
        issues.append("Missing summary")
    if not drivers:
        issues.append("No drivers given")

    for i, d in enumerate(drivers, start=1):
        sources = d.get("source_ids") or []
        if not sources:
            issues.append(f"Driver {i} cites no sources")
        for sid in sources:
            if sid not in seen_ids:
                issues.append(f"Driver {i} cites {sid}, which no tool returned")
        amount = d.get("amount")
        if amount is not None and not _matches(float(amount), seen_numbers, rounded=False):
            issues.append(f"Driver {i} amount {amount} does not appear in any tool result")

    texts = [explanation.get("summary", "")] + [d.get("description", "") for d in drivers]
    for text in texts:
        for value, rounded in _numbers_in_text(text):
            if value < MIN_TEXT_NUMBER or value in _YEARS:
                continue
            if not _matches(value, seen_numbers, rounded):
                issues.append(f"Number {value:,.2f} in text does not appear in any tool result")
    return issues
