"""Claims check: the model never produces a measured fact (non-negotiable 3).

The model returns {"text": "...", "claims": [{"span": "...", "number_keys": [...]}]}.
Every number in `text` must sit inside a claim span that occurs in the text,
and must equal (after rounding to the decimals shown) the value of one of that
claim's number_keys in the run's numbers. Anything else is claims_invalid.
`run_with_claims_check` retries once with feedback, then fails closed.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Callable, Mapping

from seo_core.numerals import extract_numbers, find_numbers, matches  # noqa: F401  (re-exported)


class ClaimsInvalid(Exception):
    code = "claims_invalid"

    def __init__(self, problems: list[str]):
        super().__init__("claims_invalid: " + "; ".join(problems))
        self.problems = problems


def _spans(text: str, span: str) -> list[tuple[int, int]]:
    out, i = [], text.find(span)
    while span and i != -1:
        out.append((i, i + len(span)))
        i = text.find(span, i + 1)
    return out


def validate_claims(text: str, claims: list[Mapping] | None,
                    numbers: Mapping[str, Decimal]) -> None:
    problems: list[str] = []
    located: list[tuple[int, int, list[str]]] = []
    for c in claims or []:
        span, keys = c.get("span") or "", list(c.get("number_keys") or [])
        unknown = [k for k in keys if k not in numbers]
        if unknown:
            problems.append(f"claim {span!r} references unknown keys {unknown}")
        where = _spans(text, span)
        if not where:
            problems.append(f"claim span {span!r} does not occur in the text")
        located += [(s, e, keys) for s, e in where]

    for n in find_numbers(text):
        candidates = [k for s, e, keys in located if s <= n.start and n.end <= e for k in keys]
        if not any(k in numbers and matches(n, numbers[k]) for k in candidates):
            shown = text[n.start:n.end]
            problems.append(f"number {shown!r} is not backed by a referenced numbers key"
                            + (f" (claim keys: {candidates})" if candidates else " (no claim)"))
    if problems:
        raise ClaimsInvalid(problems)


def run_with_claims_check(produce: Callable[[str | None], Mapping],
                          numbers: Mapping[str, Decimal]) -> Mapping:
    """produce(feedback) -> {"text", "claims"}. One retry with feedback, then fail closed."""
    out = produce(None)
    try:
        validate_claims(out.get("text", ""), out.get("claims"), numbers)
        return out
    except ClaimsInvalid as first:
        feedback = ("Your previous answer was rejected. Every number must come from the "
                    "provided numbers keys and be declared in claims. Problems: "
                    + "; ".join(first.problems))
    out = produce(feedback)
    validate_claims(out.get("text", ""), out.get("claims"), numbers)  # raises: fail closed
    return out
