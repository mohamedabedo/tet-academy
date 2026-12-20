"""Report builder: template + numbers rows -> HTML, fail-closed (blueprint 0, 5.5).

Templates are sandboxed Jinja2 with two extra forms:
  {{num:key}}      a number, injected only from a numbers row with provenance
  {{ ev(value) }}  quoted evidence (a URL, a page title), shown verbatim

The build fails with unbound_placeholder when
  * a {{num:key}} has no row, or its row lacks a value, source_table or method;
  * any number remains in the visible output that did not come from a
    {{num:...}} (a bare number typed into the template, or one smuggled in
    through a plain Jinja variable). Evidence quotes are exempt: they are
    copied from measured rows, not stated as facts.
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Iterable, Mapping

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment
from markupsafe import Markup, escape
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from seo_core.numerals import find_numbers, normalize_digits

NOT_MEASURED = "not_measured"
NOT_MEASURED_AR = "لم نقِس"
_PLACEHOLDER = re.compile(r"\{\{\s*num:([a-z0-9_.]+)\s*\}\}")
_ARABIC_DIGITS = str.maketrans("0123456789.", "٠١٢٣٤٥٦٧٨٩٫")


class BuildError(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(f"BUILD FAILED — {code}: {detail}")
        self.code = code
        self.detail = detail


def _has_provenance(r: Mapping) -> bool:
    ok_value = r.get("value_num") is not None or (r.get("value_text") or "").strip()
    return bool(ok_value and (r.get("source_table") or "").strip() and (r.get("method") or "").strip())


def format_value(r: Mapping, digits: str = "latn") -> str:
    if r.get("value_num") is None:
        text = r.get("value_text") or ""
        return NOT_MEASURED_AR if text == NOT_MEASURED else text
    v = Decimal(r["value_num"])
    s = f"{v.normalize():f}" if v == v.to_integral() else f"{v.quantize(Decimal('0.1')):f}"
    if v == v.to_integral() and abs(v) >= 1000:
        s = f"{int(v):,}"
    unit = r.get("unit") or ""
    if unit == "%":
        s += "%"
    if digits == "arab":
        s = s.translate(_ARABIC_DIGITS).replace(",", "٬").replace("%", "٪")
    return s


def build_report(template: str, numbers: Iterable[Mapping], *, context: Mapping | None = None,
                 digits: str = "latn", dynamic_keys: Iterable[str] = ()) -> str:
    """`dynamic_keys`: keys injected through num() from context data (model text blocks,
    seo_core.model_text) rather than written as {{num:key}} in the template. They are
    held to the same rule: no row with provenance, no build."""
    rows = {r["key"]: r for r in numbers}

    wanted = set(_PLACEHOLDER.findall(template)) | set(dynamic_keys)
    unbound = sorted({k for k in wanted if k not in rows or not _has_provenance(rows[k])})
    if unbound:
        raise BuildError("unbound_placeholder", f"no measured value for: {', '.join(unbound)}")

    def num(key: str) -> Markup:
        if key not in wanted:
            raise BuildError("unbound_placeholder", f"undeclared number key: {key}")
        r = rows[key]
        return Markup('<span class="num" data-key="{}" dir="ltr">{}</span>').format(key, format_value(r, digits))

    def ev(value) -> Markup:
        return Markup('<bdi class="ev" dir="auto">{}</bdi>').format(escape(value))

    env = SandboxedEnvironment(autoescape=True, undefined=StrictUndefined)
    source = _PLACEHOLDER.sub(lambda m: '{{ num("%s") }}' % m.group(1), template)
    html = env.from_string(source).render(**(context or {}), num=num, ev=ev)

    stray = _stray_numbers(html)
    if stray:
        raise BuildError("unbound_placeholder",
                         "numbers without a numbers row in the output: " + ", ".join(stray[:10]))
    return html


def _stray_numbers(html: str) -> list[str]:
    tree = HTMLParser(html)
    for sel in ("style", "script", "span.num", "bdi.ev", "template"):
        for node in tree.css(sel):
            node.decompose()
    root = tree.body or tree.root
    text = root.text(separator=" ") if root is not None else ""
    return [normalize_digits(text[n.start:n.end]) for n in find_numbers(text)]
