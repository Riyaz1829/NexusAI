"""Checks that numbers in generated text come from computed facts."""

from __future__ import annotations

import re
from typing import Any

NUM = re.compile(r"(?<![\w.])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])-?\d+(?:\.\d+)?")


def _flatten(v: Any, out: list[float]) -> None:
    if isinstance(v, bool):
        return
    if isinstance(v, (int, float)):
        out.append(float(v))
    elif isinstance(v, dict):
        for x in v.values():
            _flatten(x, out)
    elif isinstance(v, (list, tuple)):
        for x in v:
            _flatten(x, out)
    elif isinstance(v, str):
        for t in NUM.findall(v):
            out.append(float(t.replace(",", "")))


def unverified_numbers(text: str, facts: Any) -> list[str]:
    """Return numbers in `text` that do not match any fact (with rounding tolerance)."""
    known: list[float] = []
    _flatten(facts, known)
    candidates = set(known)
    for k in known:
        candidates.add(k * 100)  # fraction stated as percent
        candidates.add(k / 100)
    bad: list[str] = []
    for token in NUM.findall(text):
        val = float(token.replace(",", ""))
        if abs(val) <= 10 and val == int(val):
            continue  # small counts ("2 columns", "top 3") are not checkable claims
        decimals = len(token.split(".")[1]) if "." in token else 0
        tol = 0.5 * 10 ** (-decimals) + 1e-9
        if not any(abs(val - c) <= tol or abs(val - c) <= abs(c) * 0.005 for c in candidates):
            bad.append(token)
    return bad
