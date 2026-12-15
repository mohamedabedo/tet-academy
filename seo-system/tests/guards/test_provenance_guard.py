"""Provenance guard (non-negotiables 1 and 3).

GUARD FILE. Must never regress; never edited to make it pass.

1. Every number in an output is injected from a numbers row carrying
   source_table, source_id and method. A placeholder without such a row, or a
   bare number typed into a template, fails the build with unbound_placeholder.
2. The model never produces a measured fact. Every number in model text,
   whatever its script (Latin, Arabic-Indic), form (percentage, decimal,
   thousands separator) or shape (range such as "بين 8 و35"), must match a
   numbers key that the model's own claims reference. Otherwise
   claims_invalid: one retry, then fail closed.
3. Workers and the pipeline library never call an LLM SDK directly.
"""
from __future__ import annotations

import pathlib
import re
from decimal import Decimal

import pytest

from seo_core.report import BuildError, build_report
from seo_gateway.claims import (
    ClaimsInvalid,
    extract_numbers,
    run_with_claims_check,
    validate_claims,
)


def row(key, value, *, source_table="pages", source_id="agg:run", method="sql_aggregate", unit=None):
    return {
        "key": key,
        "value_num": Decimal(str(value)) if value is not None else None,
        "value_text": None,
        "unit": unit,
        "source_table": source_table,
        "source_id": source_id,
        "method": method,
    }


# ---------------------------------------------------------------- report build

class TestReportBuild:
    def test_bound_placeholder_renders_value(self):
        out = build_report("زحفنا {{num:pages_crawled}} صفحة", [row("pages_crawled", 28)])
        assert ("28" in out) or ("٢٨" in out)
        assert "{{" not in out

    def test_missing_number_row_fails_with_unbound_placeholder(self):
        with pytest.raises(BuildError) as e:
            build_report("زحفنا {{num:pages_crawled}} صفحة", [])
        assert e.value.code == "unbound_placeholder"
        assert "pages_crawled" in str(e.value)

    @pytest.mark.parametrize("missing", ["source_table", "method"])
    def test_number_row_without_provenance_fails(self, missing):
        r = row("pages_crawled", 28)
        r[missing] = None
        with pytest.raises(BuildError) as e:
            build_report("{{num:pages_crawled}}", [r])
        assert e.value.code == "unbound_placeholder"

    def test_number_row_without_value_fails(self):
        with pytest.raises(BuildError) as e:
            build_report("{{num:pages_crawled}}", [row("pages_crawled", None)])
        assert e.value.code == "unbound_placeholder"

    @pytest.mark.parametrize("literal", ["28", "٢٨", "45%", "٪٤٥"])
    def test_bare_number_typed_in_template_fails(self, literal):
        with pytest.raises(BuildError) as e:
            build_report(f"وجدنا {literal} صفحة {{{{num:pages_crawled}}}}", [row("pages_crawled", 28)])
        assert e.value.code == "unbound_placeholder"

    def test_one_unbound_among_many_fails_whole_build(self):
        with pytest.raises(BuildError) as e:
            build_report(
                "{{num:pages_crawled}} / {{num:pages_blocked}}",
                [row("pages_crawled", 28)],
            )
        assert e.value.code == "unbound_placeholder"
        assert "pages_blocked" in str(e.value)


# ------------------------------------------------------ number extraction

class TestExtractNumbers:
    @pytest.mark.parametrize(
        "text, expected",
        [
            ("زحفنا 28 صفحة", {Decimal("28")}),
            ("زحفنا ٢٨ صفحة", {Decimal("28")}),
            ("زحفنا ۲۸ صفحة", {Decimal("28")}),          # Extended Arabic-Indic (Persian/Urdu)
            ("الأسعار بين 8 و35 ر.س", {Decimal("8"), Decimal("35")}),
            ("الأسعار بين ٨ و٣٥ ر.س", {Decimal("8"), Decimal("35")}),
            ("من 8 إلى 35", {Decimal("8"), Decimal("35")}),
            ("8–35", {Decimal("8"), Decimal("35")}),
            ("8-35", {Decimal("8"), Decimal("35")}),
            ("نسبة 12.5%", {Decimal("12.5")}),
            ("نسبة ١٢٫٥٪", {Decimal("12.5")}),
            ("نسبة ٪١٢٫٥", {Decimal("12.5")}),
            ("1,200 منتج", {Decimal("1200")}),
            ("١٬٢٠٠ منتج", {Decimal("1200")}),
        ],
    )
    def test_extracts(self, text, expected):
        assert set(extract_numbers(text)) == expected

    def test_text_without_numbers(self):
        assert set(extract_numbers("المحتوى لا يظهر قبل تشغيل الجافاسكربت")) == set()


# ------------------------------------------------------ claims validation

NUMBERS = {"price_min": Decimal("8"), "price_max": Decimal("35"), "pages_crawled": Decimal("28")}


class TestValidateClaims:
    def test_backed_range_passes(self):
        text = "تتراوح الأسعار بين 8 و35 ر.س"
        claims = [{"span": "بين 8 و35", "number_keys": ["price_min", "price_max"]}]
        validate_claims(text, claims, NUMBERS)  # no exception

    def test_backed_arabic_indic_passes(self):
        text = "زحفنا ٢٨ صفحة"
        validate_claims(text, [{"span": "٢٨ صفحة", "number_keys": ["pages_crawled"]}], NUMBERS)

    def test_range_with_one_unbacked_end_fails(self):
        text = "تتراوح الأسعار بين 8 و35 ر.س"
        claims = [{"span": "بين 8 و35", "number_keys": ["price_min"]}]
        with pytest.raises(ClaimsInvalid) as e:
            validate_claims(text, claims, {"price_min": Decimal("8")})
        assert e.value.code == "claims_invalid"

    def test_unbacked_arabic_indic_number_fails(self):
        with pytest.raises(ClaimsInvalid) as e:
            validate_claims("زحفنا ٣٠ صفحة", [{"span": "٣٠ صفحة", "number_keys": ["pages_crawled"]}],
                            NUMBERS)
        assert e.value.code == "claims_invalid"

    def test_unbacked_range_in_arabic_fails(self):
        with pytest.raises(ClaimsInvalid):
            validate_claims("الأسعار بين 8 و35", [], {})

    def test_number_with_no_claims_fails_even_if_value_exists_in_table(self):
        # 28 is in the numbers table, but the model did not reference it.
        with pytest.raises(ClaimsInvalid):
            validate_claims("زحفنا 28 صفحة", [], NUMBERS)

    def test_claim_referencing_unknown_key_fails(self):
        with pytest.raises(ClaimsInvalid):
            validate_claims("زحفنا 28 صفحة", [{"span": "28 صفحة", "number_keys": ["made_up"]}],
                            NUMBERS)

    def test_unbacked_percentage_fails(self):
        with pytest.raises(ClaimsInvalid):
            validate_claims("تحسن بنسبة ٤٠٪", [{"span": "٤٠٪", "number_keys": ["pages_crawled"]}],
                            NUMBERS)

    def test_text_without_numbers_passes(self):
        validate_claims("المحتوى يحتاج إلى عناوين أوضح", [], {})


# ------------------------------------------------------ retry then fail closed

class TestRetryThenFailClosed:
    def _producer(self, outputs):
        calls = []

        def produce(feedback):
            calls.append(feedback)
            return outputs[len(calls) - 1]

        return produce, calls

    def test_two_bad_outputs_fail_closed_after_exactly_one_retry(self):
        bad = {"text": "زحفنا 99 صفحة", "claims": []}
        produce, calls = self._producer([bad, bad, bad])
        with pytest.raises(ClaimsInvalid) as e:
            run_with_claims_check(produce, NUMBERS)
        assert e.value.code == "claims_invalid"
        assert len(calls) == 2
        assert calls[0] is None and calls[1]  # the retry carries feedback

    def test_bad_then_good_succeeds_on_retry(self):
        bad = {"text": "زحفنا 99 صفحة", "claims": []}
        good = {"text": "زحفنا ٢٨ صفحة",
                "claims": [{"span": "٢٨ صفحة", "number_keys": ["pages_crawled"]}]}
        produce, calls = self._producer([bad, good])
        assert run_with_claims_check(produce, NUMBERS)["text"] == good["text"]
        assert len(calls) == 2


# ------------------------------------------------------ no direct LLM calls

ROOT = pathlib.Path(__file__).resolve().parents[2]
LLM_SDK = re.compile(r"^\s*(import|from)\s+(anthropic|openai|google\.generativeai|litellm)\b", re.M)


@pytest.mark.parametrize("package", ["seo_core", "seo_worker"])
def test_pipeline_and_worker_never_import_an_llm_sdk(package):
    pkg = ROOT / package
    assert pkg.is_dir(), f"{package} not found at {pkg}"
    offenders = [str(p.relative_to(ROOT)) for p in pkg.rglob("*.py") if LLM_SDK.search(p.read_text())]
    assert offenders == [], f"direct LLM SDK import outside seo_gateway: {offenders}"
