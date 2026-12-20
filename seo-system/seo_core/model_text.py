"""Model text -> report blocks whose every number is a {{num:key}} injection.

The gateway has already proven (claims check) that each number in the text equals the
value of a key its claim references. Here each such number is replaced by that key, so
the builder renders it from the numbers table like any template number, with the
row's provenance copied onto the artefact version (D-027). The text that remains has
no digits at all; the builder's stray-number scan would fail the build otherwise.

Text format (the prompts ask for it): "## " heading, "- " bullet, other lines paragraphs.
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Mapping

from seo_core.numerals import find_numbers, matches

_SENT = re.compile(r"\x00([a-z0-9_.]+)\x00")
MACROS = """{%- macro mtp(parts) -%}{%- for p in parts -%}{%- if 'k' in p -%}{{ num(p.k) }}{%- else -%}{{ p.s }}{%- endif -%}{%- endfor -%}{%- endmacro -%}
{%- macro mt(blocks) -%}{%- for b in blocks -%}
{%- if b.t == 'h' -%}<h3>{{ mtp(b.parts) }}</h3>
{%- elif b.t == 'ul' -%}<ul>{%- for it in b['items'] -%}<li>{{ mtp(it) }}</li>{%- endfor -%}</ul>
{%- else -%}<p>{{ mtp(b.parts) }}</p>{%- endif -%}
{%- endfor -%}{%- endmacro -%}
"""


class ModelTextError(Exception):
    pass


def _parts(line: str) -> list[dict]:
    bits = _SENT.split(line)
    out = []
    for i, b in enumerate(bits):
        if i % 2:
            out.append({"k": b})
        elif b:
            out.append({"s": b})
    return out


def to_blocks(text: str, claims: list[Mapping], numbers: Mapping[str, Decimal],
              units: Mapping[str, str | None] | None = None) -> tuple[list[dict], list[str]]:
    """Returns (blocks, keys used). Raises ModelTextError if a number has no backing
    key (cannot happen after a passed claims check; checked again here anyway)."""
    units = units or {}
    located = []
    for c in claims or []:
        span = c.get("span") or ""
        i = text.find(span) if span else -1
        while i != -1:
            located.append((i, i + len(span), list(c.get("number_keys") or [])))
            i = text.find(span, i + 1)
    out, pos, used = [], 0, []
    for n in find_numbers(text):
        cands = [k for s, e, ks in located if s <= n.start and n.end <= e for k in ks]
        key = next((k for k in cands if k in numbers and matches(n, numbers[k])), None)
        if key is None:
            raise ModelTextError(f"number {text[n.start:n.end]!r} has no backing key")
        end = n.end
        if units.get(key) == "%" and text[end:end + 1] in ("%", "٪"):
            end += 1                      # the builder prints the unit itself
        out.append(text[pos:n.start] + f"\x00{key}\x00")
        pos = end
        used.append(key)
    return _blocks("".join(out) + text[pos:]), sorted(set(used))


_PLACEHOLDER = re.compile(r"\{\{\s*num:([a-z0-9_.]+)\s*\}\}")


def placeholder_blocks(text: str) -> tuple[list[dict], list[str]]:
    """Reviewer-edited text (POST /model-outputs): numbers may appear only as
    {{num:key}}. Any bare digit is left in place, so the builder rejects it."""
    keys = sorted(set(_PLACEHOLDER.findall(text)))
    return _blocks(_PLACEHOLDER.sub(lambda m: f"\x00{m.group(1)}\x00", text)), keys


def _blocks(flat: str) -> list[dict]:
    blocks: list[dict] = []
    for raw in flat.replace("\r", "").split("\n"):
        line = raw.strip().replace("**", "")
        if not line:
            continue
        if line.startswith("#"):
            blocks.append({"t": "h", "parts": _parts(line.lstrip("#").strip())})
        elif line[:2] in ("- ", "* ", "• "):
            item = _parts(line[2:].strip())
            if blocks and blocks[-1]["t"] == "ul":
                blocks[-1]["items"].append(item)
            else:
                blocks.append({"t": "ul", "items": [item]})
        else:
            blocks.append({"t": "p", "parts": _parts(line)})
    return blocks


def strip_digits(text: str) -> str:
    """Page titles handed to the model as context lose their digits, so a size or SKU
    in a title cannot leak into client text as an unbacked number."""
    spans = find_numbers(text)
    for n in reversed(spans):
        text = text[:n.start] + "…" + text[n.end:]
    return re.sub(r"\s+", " ", text).strip()
