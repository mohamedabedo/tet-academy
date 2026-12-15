"""What counts as a number (D-024). Shared by the report build check and the
model gateway's claims check, so both enforce exactly the same definition.

Handles Latin digits, Arabic-Indic (٠-٩), Extended Arabic-Indic (۰-۹), the
Arabic decimal (٫) and thousands (٬) separators, percent signs (% ٪) on either
side, and ranges («بين 8 و35», «من 8 إلى 35», 8-35, 8–35): every endpoint of a
range is a number of its own.

Digits glued to a Latin letter, directly or through - _ : (H1, h2, x2, UTF-8,
og:image2), are identifiers, not numbers. An Arabic letter before digits does
not make them an identifier: «و35» is the conjunction و plus 35.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
_NUM = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
_LATIN = re.compile(r"[A-Za-z]")


@dataclass(frozen=True)
class NumberSpan:
    value: Decimal
    start: int          # offsets into the ORIGINAL text (normalisation keeps length)
    end: int
    decimals: int       # digits shown after the decimal point


def normalize_digits(text: str) -> str:
    """Map Arabic-Indic digits and separators to ASCII. Keeps string length."""
    return text.translate(_DIGITS)


def _is_identifier(norm: str, start: int) -> bool:
    if start == 0:
        return False
    prev = norm[start - 1]
    if _LATIN.match(prev):
        return True
    if prev in "-_:" and start >= 2 and _LATIN.match(norm[start - 2]):
        return True
    return False


def find_numbers(text: str) -> list[NumberSpan]:
    norm = normalize_digits(text)
    out: list[NumberSpan] = []
    for m in _NUM.finditer(norm):
        raw = m.group(0)
        # A comma not followed by exactly three digits is a list comma, not a
        # thousands separator; _NUM already only joins valid groups.
        if _is_identifier(norm, m.start()):
            continue
        # A number that continues into a Latin-letter identifier on the left,
        # e.g. the "2" in "x2", is excluded above; a trailing "." is not part of it.
        decimals = len(raw.split(".", 1)[1]) if "." in raw else 0
        out.append(NumberSpan(Decimal(raw.replace(",", "")), m.start(), m.end(), decimals))
    return out


def extract_numbers(text: str) -> list[Decimal]:
    return [n.value for n in find_numbers(text)]


def matches(shown: NumberSpan, value: Decimal) -> bool:
    """A number in text matches a stored value if it equals that value rounded
    (half-up) to the decimals the text shows: "12.5" and "13" both match a
    stored 12.53 shown at 1 and 0 decimals; "12" does not. Rounding a backed
    value is presentation, not a new fact."""
    q = Decimal(1).scaleb(-shown.decimals)
    try:
        return Decimal(value).quantize(q, rounding="ROUND_HALF_UP") == shown.value
    except Exception:
        return False
