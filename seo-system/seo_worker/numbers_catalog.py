"""Every number a report may show, defined once as a SQL aggregate over the run's
measured rows. The SQL text is stored with each numbers row (source_query), so
anyone can re-run it and get the same value: that is the provenance.

A definition whose query returns NULL (nothing to measure, e.g. a median over
zero fetched pages, or a share whose denominator is 0) becomes `not_measured`,
never 0.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from seo_core import rules


@dataclass(frozen=True)
class NumberDef:
    key: str
    sql: str                  # one value, parameter %(run)s
    source_table: str
    method: str = "sql_aggregate"
    unit: str | None = None


OK = "status = 200 and not coalesce(blocked_by_bot_protection, false)"
P = "from pages where run_id = %(run)s"


def _count(key, where, unit=None):
    return NumberDef(key, f"select count(*) {P} and {where}", "pages", unit=unit)


def _pct(key, where, base=OK):
    return NumberDef(key, f"select round(100.0 * count(*) filter (where {where})"
                          f" / nullif(count(*), 0), 1) {P} and {base}", "pages", unit="%")


TECHNICAL: list[NumberDef] = [
    NumberDef("pages_planned", "select (metrics->>'planned')::numeric from run_stages"
              " where run_id = %(run)s and key = 'crawl'", "run_stages", "stage_metric"),
    NumberDef("pages_robots_skipped", "select (metrics->>'robots_skipped')::numeric from"
              " run_stages where run_id = %(run)s and key = 'crawl'", "run_stages", "stage_metric"),
    _count("pages_crawled", "true"),
    _count("pages_ok", OK),
    _count("pages_blocked", "blocked_by_bot_protection"),
    _count("pages_redirected", "jsonb_array_length(coalesce(redirect_chain, '[]')) > 0"),
    _count("pages_4xx", "status between 400 and 499 and not blocked_by_bot_protection"),
    _count("pages_5xx", "status >= 500 and not blocked_by_bot_protection"),
    _count("pages_failed", "status is null and not coalesce(blocked_by_bot_protection, false)"),
    _count("pages_product", f"{OK} and page_type = 'product'"),
    _count("pages_category", f"{OK} and page_type = 'category'"),
    _count("pages_arabic", f"{OK} and lang ilike 'ar%%'"),
    _count("pages_noindex", f"{OK} and noindex"),
    _count("canonical_missing", f"{OK} and canonical is null"),
    _count("canonical_other", f"{OK} and canonical_self = false"),
    _count("title_missing", f"{OK} and coalesce(title, '') = ''"),
    _count("title_long", f"{OK} and title_len > {rules.TITLE_MAX}"),
    _count("title_short", f"{OK} and title_len between 1 and {rules.TITLE_MIN - 1}"),
    _count("desc_missing", f"{OK} and coalesce(meta_description, '') = ''"),
    _count("desc_long", f"{OK} and desc_len > {rules.DESC_MAX}"),
    _count("desc_short", f"{OK} and desc_len between 1 and {rules.DESC_MIN - 1}"),
    _count("h1_missing", f"{OK} and h1_count = 0"),
    _count("h1_multiple", f"{OK} and h1_count > 1"),
    _count("viewport_missing", f"{OK} and not viewport"),
    _count("jsonld_error_pages", f"{OK} and jsonld_error"),
    _count("product_schema_missing", f"{OK} and page_type = 'product' and not"
           " (coalesce(jsonld_types, '{}') && array['Product','ProductGroup'])"),
    _count("arabic_dir_wrong", f"{OK} and lang ilike 'ar%%' and coalesce(dir, '') <> 'rtl'"),
    _count("lang_missing", f"{OK} and coalesce(lang, '') = ''"),
    _pct("title_long_pct", f"title_len > {rules.TITLE_MAX}"),
    _pct("h1_issue_pct", "h1_count <> 1"),
    NumberDef("hreflang_pages", "select count(distinct page_id) from page_facts"
              " where run_id = %(run)s and key = 'hreflang'", "page_facts"),
    NumberDef("product_offers_missing", "select count(*) from page_facts where run_id = %(run)s"
              " and key = 'schema.product.has_offers' and value_num = 0", "page_facts"),
    NumberDef("product_reviews_missing", "select count(*) from page_facts where run_id = %(run)s"
              " and key = 'schema.product.has_reviews' and value_num = 0", "page_facts"),
    NumberDef("img_total", "select sum(value_num) from page_facts where run_id = %(run)s"
              " and key = 'img.count'", "page_facts"),
    NumberDef("img_missing_alt", "select sum(value_num) from page_facts where run_id = %(run)s"
              " and key = 'img.missing_alt'", "page_facts"),
    NumberDef("img_missing_alt_pct", "select round(100.0 * sum(value_num) filter (where key ="
              " 'img.missing_alt') / nullif(sum(value_num) filter (where key = 'img.count'), 0), 1)"
              " from page_facts where run_id = %(run)s", "page_facts", unit="%"),
    NumberDef("ttfb_p50", f"select round(percentile_cont(0.5) within group (order by ttfb_ms))"
              f" {P} and {OK}", "pages", unit="ms"),
    NumberDef("ttfb_p90", f"select round(percentile_cont(0.9) within group (order by ttfb_ms))"
              f" {P} and {OK}", "pages", unit="ms"),
    NumberDef("html_kb_p50", f"select round(percentile_cont(0.5) within group (order by bytes_html)"
              f" / 1024.0) {P} and {OK}", "pages", unit="KB"),
    NumberDef("words_p50", f"select round(percentile_cont(0.5) within group (order by words_server))"
              f" {P} and {OK}", "pages"),
    NumberDef("pages_rendered", "select count(*) from render_gaps where run_id = %(run)s",
              "render_gaps", "render_gap_compare"),
    NumberDef("render_words_gain_pages", "select count(*) from render_gaps where run_id = %(run)s"
              f" and rendered_words > server_words * {rules.RENDER_GAIN_RATIO}",
              "render_gaps", "render_gap_compare"),
    NumberDef("render_links_gain_pages", "select count(*) from render_gaps where run_id = %(run)s"
              f" and rendered_internal_links > server_internal_links * {rules.RENDER_GAIN_RATIO}",
              "render_gaps", "render_gap_compare"),
    NumberDef("render_requests_p50", "select round(percentile_cont(0.5) within group (order by"
              " requests)) from render_gaps where run_id = %(run)s", "render_gaps",
              "render_gap_compare"),
]

# The thresholds a reader sees in the report are numbers too: their source is
# the versioned rule set the run used (seo_core.rules), recorded against the run.
RULES: list[NumberDef] = [
    NumberDef(f"rule_{name.lower()}", f"select {value}::numeric -- seo_core.rules.{name} "
              f"({rules.VERSION})", "runs", f"rule_config:{rules.VERSION}")
    for name, value in rules.published().items()
]

# Only the latest capture per (question, engine) counts: a corrected re-paste
# replaces the earlier one instead of being counted twice (D-059).
LATEST_ANSWERS = ("select distinct on (question_id, engine) * from ai_answers where run_id = %(run)s"
                  " order by question_id, engine, captured_at desc, created_at desc")
_A = f"from ({LATEST_ANSWERS}) a where true"
_BRAND = ("(select (q->>'is_brand')::boolean from runs r join question_sets s on s.id ="
          " r.question_set_id, jsonb_array_elements(s.questions) q where r.id = a.run_id"
          " and q->>'question_id' = a.question_id)")

AI_VISIBILITY: list[NumberDef] = [
    NumberDef("aivis_questions", "select jsonb_array_length(s.questions) from runs r join"
              " question_sets s on s.id = r.question_set_id where r.id = %(run)s", "runs",
              "question_set_size"),
    NumberDef("aivis_engines", "select cardinality(s.engines) from runs r join question_sets s"
              " on s.id = r.question_set_id where r.id = %(run)s", "runs", "question_set_size"),
    NumberDef("aivis_expected", "select jsonb_array_length(s.questions) * cardinality(s.engines)"
              " from runs r join question_sets s on s.id = r.question_set_id where r.id = %(run)s",
              "runs", "question_set_size"),
    NumberDef("aivis_captured", f"select count(*) {_A}", "ai_answers", "string_match_v1"),
    NumberDef("aivis_nonbrand_answers", f"select count(*) {_A} and not {_BRAND}", "ai_answers",
              "string_match_v1"),
    NumberDef("aivis_nonbrand_mentions", f"select count(*) filter (where brand_mentioned) {_A}"
              f" and not {_BRAND} having count(*) > 0", "ai_answers", "string_match_v1"),
    NumberDef("aivis_brand_answers", f"select count(*) {_A} and {_BRAND}", "ai_answers",
              "string_match_v1"),
    NumberDef("aivis_brand_mentions", f"select count(*) filter (where brand_mentioned) {_A}"
              f" and {_BRAND} having count(*) > 0", "ai_answers", "string_match_v1"),
    NumberDef("aivis_cited_domain", f"select count(*) filter (where brand_cited_domain) {_A}"
              " having count(*) > 0", "ai_answers", "string_match_v1"),
] + [
    NumberDef(f"aivis_nonbrand_mentions_{e}", f"select count(*) filter (where brand_mentioned)"
              f" {_A} and engine = '{e}' and not {_BRAND} having count(*) > 0", "ai_answers",
              "string_match_v1")
    for e in ("chatgpt", "gemini", "google_ai_overview")
] + [
    NumberDef(f"aivis_nonbrand_answers_{e}", f"select count(*) {_A} and engine = '{e}' and not"
              f" {_BRAND}", "ai_answers", "string_match_v1")
    for e in ("chatgpt", "gemini", "google_ai_overview")
]


def compute(conn, run_id, defs: list[NumberDef]) -> list[dict]:
    """Run every definition for one run. Returns numbers rows (without version id)."""
    now = datetime.now(timezone.utc)
    rows = []
    for d in defs:
        r = conn.execute(d.sql, {"run": run_id}).fetchone()
        value = r[0] if r else None
        rows.append({
            "key": d.key,
            "value_num": Decimal(value) if value is not None else None,
            "value_text": None if value is not None else "not_measured",
            "unit": d.unit, "source_table": d.source_table, "source_id": f"run:{run_id}",
            "source_query": d.sql, "method": d.method if value is not None else f"{d.method}:not_measured",
            "measured_at": now,
        })
    return rows


def run_meta(conn, run_id) -> list[dict]:
    """Text facts about the run itself (dates are numbers too: they need a source)."""
    r = conn.execute("select coalesce(started_at, created_at) from runs where id = %s",
                     (run_id,)).fetchone()
    return [{"key": "run_date", "value_num": None, "value_text": r[0].date().isoformat(),
             "unit": None, "source_table": "runs", "source_id": str(run_id),
             "source_query": "select coalesce(started_at, created_at) from runs where id = :run",
             "method": "run_timestamp", "measured_at": r[0]}]
