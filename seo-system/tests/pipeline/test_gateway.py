"""Model gateway (Phase 4) against a real database and a scripted provider:
versioned prompts, schema validation, claims check with one retry, model_calls
logging, the per-run cost cap, and model text reaching reports only through
{{num:key}} injection."""
from __future__ import annotations

import json
from decimal import Decimal

import psycopg
import pytest
from psycopg.types.json import Jsonb

from seo_app.db import connect
from seo_core.model_text import MACROS, strip_digits, to_blocks
from seo_core.report import BuildError, build_report
from seo_core.run_state import IllegalTransition, transition
from seo_gateway.gateway import Gateway, GatewayError, estimate, facts_block, numeric_facts
from seo_gateway.providers import FakeProvider, ProviderError, ProviderResult, from_env
from seo_worker import numbers_catalog as nc
from seo_worker.runner import InlineQueue, Runner, create_run

FACTS = [
    {"key": "title_long", "value_num": Decimal(12), "unit": None},
    {"key": "img_missing_alt_pct", "value_num": Decimal("42.4"), "unit": "%"},
    {"key": "ttfb_p50", "value_num": None, "value_text": "not_measured", "unit": "ms"},
    {"key": "run_date", "value_num": None, "value_text": "2026-12-20", "unit": None},
]
NUMBERS = numeric_facts(FACTS)


def reply(text, claims=()):
    return {"text": text, "claims": [{"span": s, "number_keys": list(k)} for s, k in claims]}


GOOD = reply("## الخلاصة\n- عندنا 12 صفحة عنوانها طويل، و42% من الصور بلا نص بديل.",
             [("12 صفحة عنوانها طويل", ["title_long"]), ("42% من الصور", ["img_missing_alt_pct"])])
BAD = reply("بطء الموقع يضيّع 20% من المبيعات في 2026.")


@pytest.fixture()
def run(site):
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        rid = create_run(c, tenant_id=site["tenant"], site_id=site["site"],
                         requested_by=site["user"])
    yield rid
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        try:
            transition(c, rid, "canceled")
        except IllegalTransition:
            pass
        c.commit()


def gw(site, rid, provider, storage=None):
    c = connect(site["app"], tenant_id=site["tenant"])
    return c, Gateway(c, provider, tenant_id=site["tenant"], run_id=rid, storage=storage)


def calls(site, rid):
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        return c.execute("select purpose, status, attempt, model, input_tokens, output_tokens,"
                         " cost_usd, error_detail, request_ref from model_calls where run_id = %s"
                         " order by created_at, attempt", (rid,)).fetchall()


# ------------------------------------------------------------------ the call
def test_ok_call_uses_the_active_prompt_version_and_logs_cost(site, run, storage):
    p = FakeProvider([GOOD], output_tokens=500)
    c, g = gw(site, run, p, storage)
    facts = facts_block(FACTS, {"title_long": "صفحات عنوانها طويل"}, {"name": "متجر"})
    r = g.call("analysis", facts=facts, numbers=NUMBERS, user="اكتب")
    req = p.requests[0]
    pv = c.execute("select v.model, v.max_tokens, v.effort, v.id from prompt_versions v join"
                   " prompts p on p.id = v.prompt_id where p.key = 'analysis'"
                   " and v.status = 'active'").fetchone()
    assert (req.model, req.max_tokens, req.effort) == pv[:3]
    assert r.prompt_version_id == str(pv[3]) and r.attempts == 1
    # facts first, then the prompt body, each behind a cache breakpoint (5.3)
    assert req.system[0] == (facts, True) and req.system[1][1] is True
    assert req.output_schema["required"] == ["text", "claims"]
    assert r.used_keys == ["img_missing_alt_pct", "title_long"]
    assert r.numbers == {"img_missing_alt_pct": "42.4", "title_long": "12"}
    [row] = calls(site, run)
    assert row[:4] == ("analysis", "ok", 1, pv[0]) and row[5] == 500
    in_tok = row[4]
    # Sonnet-class list price: $2 in, $10 out per MTok
    assert row[6] == ((Decimal(in_tok) * 2 + 500 * 10) / 1_000_000).quantize(Decimal("0.00001"))
    assert row[8].startswith("t/")                        # request kept as evidence
    c.close()


def test_facts_block_offers_only_numeric_and_not_measured_facts():
    block = facts_block(FACTS, {}, {"name": "x", "register": "saudi"})
    assert "title_long | 12 |" in block and "img_missing_alt_pct | 42.4 | %" in block
    assert "ttfb_p50 | not_measured | ms" in block
    assert "run_date" not in block and "register: saudi" in block
    assert facts_block(list(reversed(FACTS)), {}, {"name": "x", "register": "saudi"}) == block


def test_claims_invalid_is_retried_once_with_feedback_then_accepted(site, run):
    p = FakeProvider([BAD, GOOD])
    c, g = gw(site, run, p)
    r = g.call("analysis", facts="F", numbers=NUMBERS, user="اكتب")
    assert r.attempts == 2 and r.output == GOOD
    second = p.requests[1].messages
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    assert "20" in second[2]["content"] and "rejected" in second[2]["content"]
    rows = calls(site, run)
    assert [(x[1], x[2]) for x in rows] == [("claims_invalid", 1), ("ok", 2)]
    assert "'20'" in rows[0][7] and "'2026'" in rows[0][7]
    assert all(x[6] > 0 for x in rows)                    # a rejected attempt still costs
    c.close()


def test_claims_invalid_twice_fails_closed(site, run):
    p = FakeProvider([BAD, BAD])
    c, g = gw(site, run, p)
    with pytest.raises(GatewayError) as e:
        g.call("analysis", facts="F", numbers=NUMBERS, user="اكتب")
    assert e.value.code == "claims_invalid" and not e.value.retryable
    assert [x[1] for x in calls(site, run)] == ["claims_invalid", "claims_invalid"]
    assert len(p.requests) == 2                           # one retry, never a third
    c.close()


@pytest.mark.parametrize("text,claims,ok", [
    ("٤٢٫٤٪ من الصور بلا نص بديل", [("٤٢٫٤٪ من الصور", ["img_missing_alt_pct"])], True),
    ("٤٢٪ من الصور بلا نص بديل", [("٤٢٪ من الصور", ["img_missing_alt_pct"])], True),   # rounded
    ("٤٣٪ من الصور بلا نص بديل", [("٤٣٪ من الصور", ["img_missing_alt_pct"])], False),
    ("بين 12 و15 صفحة", [("بين 12 و15 صفحة", ["title_long"])], False),             # range end unbacked
    ("12 صفحة", [("12 صفحة", ["ttfb_p50"])], False),                               # not_measured key
    ("12 صفحة", [("13 صفحة", ["title_long"])], False),                             # span not in text
    ("كل الصفحات سليمة", [], True),
])
def test_numbers_in_every_script_and_shape_must_be_backed(site, run, text, claims, ok):
    c, g = gw(site, run, FakeProvider([reply(text, claims)] * 2))
    if ok:
        assert g.call("analysis", facts="F", numbers=NUMBERS, user="x").output["text"] == text
    else:
        with pytest.raises(GatewayError, match="claims_invalid"):
            g.call("analysis", facts="F", numbers=NUMBERS, user="x")
    c.close()


def test_schema_violation_is_invalid_json_without_retry(site, run):
    p = FakeProvider([{"text": "x"}])                     # claims missing
    c, g = gw(site, run, p)
    with pytest.raises(GatewayError, match="invalid_json"):
        g.call("analysis", facts="F", numbers=NUMBERS, user="x")
    assert [x[1] for x in calls(site, run)] == ["invalid_json"] and len(p.requests) == 1
    c.close()


def test_truncated_and_refused_outputs_fail_closed(site, run):
    cut = ProviderResult(text='{"text": "## الخلاصة', input_tokens=10, output_tokens=6000,
                         stop_reason="max_tokens")
    refused = ProviderResult(text="", input_tokens=10, output_tokens=3, stop_reason="refusal")
    c, g = gw(site, run, FakeProvider([cut, refused]))
    with pytest.raises(GatewayError, match="invalid_json"):
        g.call("analysis", facts="F", numbers=NUMBERS, user="x")
    with pytest.raises(GatewayError, match="model_refused"):
        g.call("analysis", facts="F", numbers=NUMBERS, user="x")
    assert [x[1] for x in calls(site, run)] == ["invalid_json", "refused"]
    c.close()


def test_provider_errors_are_logged_and_keep_their_retryability(site, run):
    c, g = gw(site, run, FakeProvider([ProviderError("provider_unavailable", "503", True)]))
    with pytest.raises(GatewayError) as e:
        g.call("analysis", facts="F", numbers=NUMBERS, user="x")
    assert e.value.code == "provider_unavailable" and e.value.retryable
    [row] = calls(site, run)
    assert row[1] == "error" and row[6] == 0 and "503" in row[7]
    c.close()


# ------------------------------------------------------------------ cost cap
def test_budget_exceeded_refuses_before_calling_the_model(site, run):
    with psycopg.connect(site["admin"], autocommit=True) as a:
        a.execute("update runs set cost_budget_usd = 0.01 where id = %s", (run,))
    p = FakeProvider([GOOD])
    c, g = gw(site, run, p)
    with pytest.raises(GatewayError) as e:
        g.call("analysis", facts="F", numbers=NUMBERS, user="x")
    assert e.value.code == "budget_exceeded" and p.requests == []
    [row] = calls(site, run)
    assert row[1] == "budget_exceeded" and row[6] == 0 and "budget 0.0100" in row[7]
    c.close()


def test_budget_counts_spend_so_far_and_the_default_cap_is_sixty_cents(site, run):
    c, g = gw(site, run, FakeProvider([GOOD, GOOD]))
    assert g.budget() == Decimal("0.60")
    g.call("analysis", facts="F", numbers=NUMBERS, user="x")        # fits
    pv = c.execute("select id from prompt_versions limit 1").fetchone()[0]
    c.execute("insert into model_calls (tenant_id, run_id, prompt_version_id, model, purpose,"
              " cost_usd, status) values (%s,%s,%s,'m','earlier',0.55,'ok')",
              (site["tenant"], run, pv))
    c.commit()
    with pytest.raises(GatewayError, match="budget_exceeded"):     # worst case > 0.05 left
        g.call("analysis", facts="F", numbers=NUMBERS, user="x")
    c.close()


def test_missing_price_fails_closed_and_tenant_prompt_version_wins(site, run):
    with psycopg.connect(site["admin"], autocommit=True) as a:
        pid = a.execute("insert into prompts (tenant_id, key) values (%s,'analysis')"
                        " returning id", (site["tenant"],)).fetchone()[0]
        a.execute("insert into prompt_versions (tenant_id, prompt_id, version, body,"
                  " output_schema, model, max_tokens, status) select %s, %s, 1, 'tenant body',"
                  " output_schema, 'unpriced-model', 100, 'active' from prompt_versions limit 1",
                  (site["tenant"], pid))
    p = FakeProvider([GOOD])
    c, g = gw(site, run, p)
    try:
        assert g.prompt("analysis").body == "tenant body"
        with pytest.raises(GatewayError, match="price_missing"):
            g.call("analysis", facts="F", numbers=NUMBERS, user="x")
        assert p.requests == []
    finally:
        c.close()
        with psycopg.connect(site["admin"], autocommit=True) as a:
            a.execute("delete from prompt_versions where prompt_id = %s", (pid,))
            a.execute("delete from prompts where id = %s", (pid,))


def test_estimate_is_max_tokens_times_price_per_selected_step(site, run):
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        e = estimate(c, run, ["technical_audit", "content_brief"])
        only = estimate(c, run, ["ai_visibility"])
    assert [s["step"] for s in e["steps"]] == ["analysis", "extract_facts", "brief"]
    # analysis: 20k input @ $2.50 + 6000 out @ $10 = 0.05 + 0.06
    assert e["steps"][0]["ceiling_usd"] == "0.11000"
    assert Decimal(e["ceiling_usd"]) < Decimal("0.60") and e["within_budget"]
    assert only["ceiling_usd"] == "0" and only["steps"] == []


# ------------------------------------------------------------------ prompt versions
def test_active_prompt_versions_are_frozen_and_the_app_cannot_write_prompts(site):
    with psycopg.connect(site["admin"], autocommit=True) as a:
        with pytest.raises(psycopg.errors.CheckViolation, match="prompt_version_frozen"):
            a.execute("update prompt_versions set body = 'edited' where status = 'active'")
        with pytest.raises(psycopg.errors.CheckViolation, match="prompt_version_frozen"):
            a.execute("update prompt_versions set model = 'other' where status = 'active'")
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("update prompt_versions set status = 'retired'")


def test_model_ids_live_only_in_the_seed_migration():
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parents[2]
    pat = re.compile(r"claude-(sonnet|haiku|opus|fable)-\d")
    hits = [str(p.relative_to(root)) for pkg in ("seo_core", "seo_worker", "seo_gateway", "seo_app")
            for p in (root / pkg).rglob("*.py") if pat.search(p.read_text())]
    assert hits == []
    assert pat.search((root / "seo_db/migrations/0002_model_layer.up.sql").read_text())


def test_no_key_means_no_provider():
    assert from_env({}) is None and from_env({"ANTHROPIC_API_KEY": "  "}) is None


# ------------------------------------------------------------------ model text -> report
def test_model_text_numbers_become_injections_and_nothing_else_survives():
    blocks, keys = to_blocks(GOOD["text"], GOOD["claims"], NUMBERS,
                             {"img_missing_alt_pct": "%", "title_long": None})
    assert keys == ["img_missing_alt_pct", "title_long"]
    assert blocks[0] == {"t": "h", "parts": [{"s": "الخلاصة"}]}
    item = blocks[1]["items"][0]
    assert {"k": "title_long"} in item and {"k": "img_missing_alt_pct"} in item
    assert not any(ch.isdigit() for p in item if "s" in p for ch in p["s"])
    rows = [{"key": k, "value_num": NUMBERS[k], "unit": u, "source_table": "pages",
             "method": "sql_aggregate"} for k, u in (("title_long", None), ("img_missing_alt_pct", "%"))]
    html = build_report(MACROS + "<main>{{ mt(b) }}</main>", rows, context={"b": blocks},
                        dynamic_keys=keys)
    assert 'data-key="title_long" dir="ltr">12<' in html and ">42.4%<" in html
    assert "%%" not in html


def test_a_dynamic_key_without_provenance_or_a_smuggled_number_fails_the_build():
    blocks = [{"t": "p", "parts": [{"k": "title_long"}]}]
    with pytest.raises(BuildError, match="unbound_placeholder"):
        build_report(MACROS + "{{ mt(b) }}", [], context={"b": blocks}, dynamic_keys=["title_long"])
    with pytest.raises(BuildError, match="unbound_placeholder"):        # undeclared key
        build_report(MACROS + "{{ mt(b) }}", [{"key": "title_long", "value_num": 1,
                     "source_table": "p", "method": "m"}], context={"b": blocks})
    smuggled = [{"t": "p", "parts": [{"s": "خسارة 20 بالمئة"}]}]
    with pytest.raises(BuildError, match="unbound_placeholder"):
        build_report(MACROS + "{{ mt(b) }}", [], context={"b": smuggled})


def test_titles_lose_their_digits_before_reaching_the_model():
    assert strip_digits("قهوة سعودية 250 جرام - ٣ نكهات") == "قهوة سعودية … جرام - … نكهات"


# ------------------------------------------------------------------ the pipeline stage
def _free(site, rid):
    """Release the site's single active-run slot (ready_for_review has no cancel edge)."""
    with psycopg.connect(site["admin"], autocommit=True) as a:
        a.execute("update runs set status = 'canceled' where id = %s", (rid,))

def _pipeline(site, storage, monkeypatch, provider, with_questions=True):
    from seo_worker import runner as runner_mod
    from seo_worker import stages as stages_mod
    q = InlineQueue(sleep=lambda s: None)
    r = Runner(site["settings"], q, storage=storage, provider=provider)
    q.runner = r
    fake = dict(stages_mod.STAGES)
    fake.update({k: (lambda ctx: {"ok": 1}) for k in ("crawl", "catalog", "render")})
    monkeypatch.setattr(runner_mod, "STAGES", fake)
    qs = None
    if with_questions:
        with psycopg.connect(site["admin"], autocommit=True) as a:
            qs = a.execute(
                "insert into question_sets (tenant_id, client_id, name, questions) values"
                " (%s,%s,'v1',%s) returning id",
                (site["tenant"], site["client"], Jsonb([
                    {"question_id": "q1", "question_text": "وش أفضل تمر سكري؟", "intent": "best_of",
                     "is_brand": False},
                    {"question_id": "q2", "question_text": "متجر تمر موثوق؟", "intent": "trust",
                     "is_brand": True}]))).fetchone()[0]
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        rid = create_run(c, tenant_id=site["tenant"], site_id=site["site"],
                         requested_by=site["user"], question_set_id=qs)
    r.start_run(site["tenant"], rid)
    q.drain()
    return r, q, rid


def test_build_with_a_model_writes_analysis_and_brief_with_full_provenance(site, storage, monkeypatch):
    analysis = reply("## الخلاصة\nالحد الأعلى لطول العنوان عندنا 60 حرفًا، وفحصنا 0 صفحة.",
                     [("60 حرفًا", ["rule_title_max"]), ("0 صفحة", ["pages_crawled"])])
    topics = reply("- تمر سكري\n- قهوة سعودية")
    brief = reply("## الصفحة المقترحة\nصفحة دليل للتمر السكري.\n## لماذا هذه الصفحة\n"
                  "من 2 سؤال في القياس ما ذُكر البراند.",
                  [("2 سؤال", ["aivis_questions"])])
    p = FakeProvider([BAD, analysis, topics, brief])          # analysis needs its one retry
    r, q, rid = _pipeline(site, storage, monkeypatch, p)
    r.request_build(site["tenant"], rid)
    q.drain()
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        assert c.execute("select status from runs where id = %s", (rid,)).fetchone()[0] \
            == "ready_for_review"
        versions = {k: (pb, pv, mc, ok, ref) for k, pb, pv, mc, ok, ref in c.execute(
            "select a.kind, v.produced_by, v.prompt_version_id, v.model_call_id, v.build_ok,"
            " v.body_ref from artefact_versions v join artefacts a on a.id = v.artefact_id"
            " where a.run_id = %s", (rid,))}
        assert set(versions) == {"technical_audit", "ai_visibility", "content_brief"}
        assert versions["content_brief"][0] == "model:brief"
        assert versions["technical_audit"][0] == "builder:v1"
        assert all(versions[k][1] and versions[k][2] for k in ("technical_audit", "content_brief"))
        assert versions["ai_visibility"][1] is None
        nums = dict(c.execute(
            "select a.kind || ':' || n.key, n.source_table from numbers n join artefact_versions v"
            " on v.id = n.artefact_version_id join artefacts a on a.id = v.artefact_id"
            " where a.run_id = %s", (rid,)).fetchall())
        assert nums["technical_audit:rule_title_max"] == "runs"
        assert nums["content_brief:aivis_questions"] == "runs"
        statuses = [s for (s,) in c.execute("select status from model_calls where run_id = %s"
                                            " order by created_at", (rid,))]
        assert statuses == ["claims_invalid", "ok", "ok", "ok"]
        purposes = [s for (s,) in c.execute("select purpose from model_calls where run_id = %s"
                                            " and status = 'ok' order by created_at", (rid,))]
        assert purposes == ["analysis", "extract_facts:topics", "brief"]
        body = storage.get(versions["technical_audit"][4]).decode()
        brief_html = storage.get(versions["content_brief"][4]).decode()
    assert "القراءة التحليلية" in body and 'data-key="rule_title_max"' in body
    assert "صفحة دليل للتمر السكري" in brief_html and 'data-key="aivis_questions"' in brief_html
    # brief got the store topics and only the non-brand questions
    brief_req = p.requests[3].messages[0]["content"]
    assert "تمر سكري" in brief_req and "وش أفضل تمر سكري؟" in brief_req
    assert "متجر تمر موثوق؟" not in brief_req
    _free(site, rid)


def test_without_a_provider_model_steps_are_skipped_and_reports_still_build(site, storage, monkeypatch):
    r, q, rid = _pipeline(site, storage, monkeypatch, None, with_questions=False)
    r.request_build(site["tenant"], rid)
    q.drain()
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        st, m = c.execute("select status, metrics from run_stages where run_id = %s and"
                          " key = 'model_analysis'", (rid,)).fetchone()
        kinds = [k for (k,) in c.execute("select a.kind from artefacts a where run_id = %s", (rid,))]
        status = c.execute("select status from runs where id = %s", (rid,)).fetchone()[0]
    _free(site, rid)
    assert st == "skipped" and m["skipped"] == "provider_not_configured"
    assert kinds == ["technical_audit"] and status == "ready_for_review"


def test_a_model_that_keeps_inventing_numbers_fails_the_run_closed(site, storage, monkeypatch):
    p = FakeProvider([BAD, BAD])
    r, q, rid = _pipeline(site, storage, monkeypatch, p, with_questions=False)
    r.request_build(site["tenant"], rid)
    q.drain()
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        run = c.execute("select status, error_code from runs where id = %s", (rid,)).fetchone()
        st = c.execute("select status, error_code from run_stages where run_id = %s and"
                       " key = 'model_analysis'", (rid,)).fetchone()
        arts = c.execute("select count(*) from artefacts where run_id = %s", (rid,)).fetchone()[0]
    assert run == ("failed", "claims_invalid") and st == ("failed", "claims_invalid")
    assert arts == 0 and len(p.requests) == 2           # nothing unverified was published
