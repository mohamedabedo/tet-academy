"""Runner and build against a real database: retries, state machine, idempotency, provenance."""
from __future__ import annotations

import re

import pytest

from seo_app.db import connect
from seo_core.run_state import IllegalTransition, transition
from seo_worker import runner as runner_mod
from seo_worker import stages as stages_mod
from seo_worker.runner import InlineQueue, Runner, create_run
from seo_worker.stages import StageError


def make(site, storage, monkeypatch, overrides: dict):
    slept = []
    q = InlineQueue(sleep=slept.append)
    r = Runner(site["settings"], q, storage=storage)
    q.runner = r
    fake = dict(stages_mod.STAGES)
    fake.update(overrides)
    monkeypatch.setattr(runner_mod, "STAGES", fake)
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        rid = create_run(c, tenant_id=site["tenant"], site_id=site["site"],
                         requested_by=site["user"])
    return r, q, rid, slept


def state(site, rid):
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        run = c.execute("select status, error_code from runs where id=%s", (rid,)).fetchone()
        st = dict((k, (s, a, e)) for k, s, a, e in c.execute(
            "select key, status, attempt, error_code from run_stages where run_id=%s", (rid,)))
    return run, st


def ok(ctx):
    return {"ok": 1}


def finish_run(site, rid):
    """Free the site's single active-run slot for the next test."""
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        try:
            transition(c, rid, "canceled")
        except IllegalTransition:
            pass
        c.commit()


def test_flaky_stage_is_retried_with_backoff_then_succeeds(site, storage, monkeypatch):
    calls = {"n": 0}

    def flaky(ctx):
        calls["n"] += 1
        if calls["n"] < 3:
            raise StageError("site_unreachable", "timeout")
        return {"pages": 1}

    r, q, rid, slept = make(site, storage, monkeypatch,
                            {"crawl": flaky, "catalog": ok, "render": ok})
    r.start_run(site["tenant"], rid)
    q.drain()
    run, st = state(site, rid)
    assert slept == [30.0, 120.0]                      # backoff 30s, then 2m
    assert st["crawl"] == ("done", 3, None)
    assert run == ("awaiting_evidence", None)
    finish_run(site, rid)


def test_stage_fails_run_after_one_attempt_plus_three_retries(site, storage, monkeypatch):
    def down(ctx):
        raise StageError("site_unreachable", "connection refused")

    r, q, rid, slept = make(site, storage, monkeypatch, {"crawl": down})
    r.start_run(site["tenant"], rid)
    q.drain()
    run, st = state(site, rid)
    assert slept == [30.0, 120.0, 600.0]
    assert st["crawl"] == ("failed", 4, "site_unreachable")
    assert run == ("failed", "site_unreachable")
    assert st["catalog"][0] in ("pending", "skipped")


def test_deterministic_error_is_not_retried(site, storage, monkeypatch):
    def robots(ctx):
        raise StageError("robots_disallow", "Disallow: /", retryable=False)

    r, q, rid, slept = make(site, storage, monkeypatch, {"crawl": robots})
    r.start_run(site["tenant"], rid)
    q.drain()
    run, st = state(site, rid)
    assert slept == [] and st["crawl"] == ("failed", 1, "robots_disallow")
    assert run == ("failed", "robots_disallow")


def test_unexpected_exception_is_recorded_and_retried(site, storage, monkeypatch):
    calls = {"n": 0}

    def boom(ctx):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("parser exploded")
        return {}

    r, q, rid, _ = make(site, storage, monkeypatch, {"crawl": boom, "catalog": ok, "render": ok})
    r.start_run(site["tenant"], rid)
    q.drain()
    _, st = state(site, rid)
    assert st["crawl"] == ("done", 2, None)
    finish_run(site, rid)


def test_done_stage_is_not_rerun_and_duplicate_jobs_are_dropped(site, storage, monkeypatch):
    calls = {"n": 0}

    def count(ctx):
        calls["n"] += 1
        return {}

    r, q, rid, _ = make(site, storage, monkeypatch, {"crawl": count, "catalog": ok, "render": ok})
    r.start_run(site["tenant"], rid)
    r.start_run(site["tenant"], rid)                    # second start: illegal, ignored
    q.drain()
    r.run_stage(site["tenant"], rid, "crawl")           # replayed job for a done stage
    q.drain()
    assert calls["n"] == 1
    finish_run(site, rid)


def test_illegal_transition_raises_409(site, storage, monkeypatch):
    r, q, rid, _ = make(site, storage, monkeypatch, {})
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        with pytest.raises(IllegalTransition) as e:
            transition(c, rid, "ready_for_review")      # queued -> ready_for_review
        assert e.value.status == 409 and e.value.current == "queued"
        c.rollback()
    with pytest.raises(IllegalTransition):
        r.request_build(site["tenant"], rid)            # build before measuring
    finish_run(site, rid)


def test_canceled_run_stops_before_the_next_stage(site, storage, monkeypatch):
    calls = []

    def cancel_during_crawl(ctx):
        calls.append("crawl")
        with connect(site["app"], tenant_id=site["tenant"]) as c2:
            transition(c2, ctx.run["id"], "canceled")
            c2.commit()
        return {}

    r, q, rid, _ = make(site, storage, monkeypatch,
                        {"crawl": cancel_during_crawl, "catalog": lambda ctx: calls.append("catalog")})
    r.start_run(site["tenant"], rid)
    q.drain()
    run, st = state(site, rid)
    assert run[0] == "canceled" and calls == ["crawl"] and st["catalog"][0] == "skipped"


# ------------------------------------------------------------- build with real stages
def seed_pages(site, storage, rid):
    """Pages as the crawl + catalogue stages would leave them (no network)."""
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        rows = [("https://t.test/", "home", "ar", "rtl", "متجر تمر — تمور فاخرة", 1, True),
                ("https://t.test/products/sukari", "product", "ar", "rtl",
                 "تمر سكري فاخر من القصيم — أفضل أنواع التمور السعودية للهدايا والمناسبات", 2, False),
                ("https://t.test/collections/dates", "category", "ar", None, "تمور", 0, True)]
        for url, ptype, lang, d, title, h1, canon in rows:
            key, _ = storage.put(c, tenant_id=site["tenant"], run_id=rid, name=url[-8:] + ".html",
                                 data=b"<html><body><p>x</p></body></html>", mime="text/html")
            c.execute("insert into pages (tenant_id, run_id, url, status, page_type, lang, dir,"
                      " title, title_len, h1_count, canonical_self, viewport, jsonld_types,"
                      " jsonld_error, ttfb_ms, bytes_html, words_server, redirect_chain,"
                      " evidence_html_ref, noindex)"
                      " values (%s,%s,%s,200,%s,%s,%s,%s,%s,%s,%s,true,%s,false,300,90000,700,"
                      " '[]', %s, false)",
                      (site["tenant"], rid, url, ptype, lang, d, title, len(title), h1, canon,
                       ["Product"] if ptype == "product" else [], key))
        c.execute("insert into pages (tenant_id, run_id, url, status, blocked_by_bot_protection)"
                  " values (%s,%s,'https://t.test/blocked',429,true)", (site["tenant"], rid))
        c.commit()


def crawl_metrics(ctx):
    return {"planned": 5, "robots_skipped": 1}


def test_build_writes_versions_with_complete_provenance(site, storage, monkeypatch):
    r, q, rid, _ = make(site, storage, monkeypatch,
                        {"crawl": crawl_metrics, "catalog": ok, "render": ok})
    seed_pages(site, storage, rid)
    r.start_run(site["tenant"], rid)
    q.drain()
    r.request_build(site["tenant"], rid)
    q.drain()
    run, st = state(site, rid)
    assert run == ("ready_for_review", None), st
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        vid, ref, ok_ = c.execute(
            "select v.id, v.body_ref, v.build_ok from artefact_versions v join artefacts a on"
            " a.id = v.artefact_id where a.run_id = %s and a.kind = 'technical_audit'",
            (rid,)).fetchone()
        nums = {k: (vn, vt, src, m, q_) for k, vn, vt, src, m, q_ in c.execute(
            "select key, value_num, value_text, source_table, method, source_query from numbers"
            " where artefact_version_id = %s", (vid,))}
    body = storage.get(ref).decode()
    assert ok_
    # every number shown is a numbers row bound to THIS version, with provenance
    shown = re.findall(r'class="num" data-key="([a-z0-9_.]+)"', body)
    assert shown and set(shown) == set(nums)
    assert all(src and m and (vn is not None or vt) for vn, vt, src, m, _ in nums.values())
    assert nums["pages_crawled"][0] == 4 and nums["pages_blocked"][0] == 1
    assert nums["title_long"][0] == 1 and nums["h1_multiple"][0] == 1
    assert nums["arabic_dir_wrong"][0] == 1 and nums["pages_robots_skipped"][0] == 1
    assert nums["pages_rendered"][0] == 0
    assert nums["rule_title_max"][2] == "runs" and nums["rule_title_max"][3].startswith("rule_config")
    assert "select count(*) from pages" in nums["pages_crawled"][4]
    assert nums["run_date"][1] and nums["run_date"][3] == "run_timestamp"
    # nothing measurable from zero rendered pages: not_measured, never 0
    assert nums["render_requests_p50"][1] == "not_measured"


def test_failed_build_is_recorded_and_fails_the_run_without_retry(site, storage, monkeypatch):
    r, q, rid, slept = make(site, storage, monkeypatch, {"crawl": ok, "catalog": ok, "render": ok})
    seed_pages(site, storage, rid)
    monkeypatch.setattr(stages_mod, "TEMPLATES", _bad_templates())
    r.start_run(site["tenant"], rid)
    q.drain()
    r.request_build(site["tenant"], rid)
    q.drain()
    run, st = state(site, rid)
    assert run == ("failed", "unbound_placeholder") and slept == []
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        bad = c.execute("select build_ok, build_error, (select count(*) from numbers n where"
                        " n.artefact_version_id = v.id) from artefact_versions v join artefacts a"
                        " on a.id = v.artefact_id where a.run_id = %s", (rid,)).fetchone()
    assert bad[0] is False and "pages_typo" in bad[1] and bad[2] == 0


def _bad_templates():
    import pathlib
    import tempfile
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "technical_audit.html.j2").write_text("<p>{{num:pages_typo}}</p>")
    (d / "ai_visibility.html.j2").write_text("<p>{{num:run_date}}</p>")
    return d


def test_no_answers_means_mentions_not_measured_never_zero(site, storage, monkeypatch):
    """A client must never read '0 mentions' when nothing was captured (D-051)."""
    from seo_core.aivis import default_questions
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        qs = c.execute("insert into question_sets (tenant_id, client_id, name, questions)"
                       " values (%s,%s,'t',%s) returning id",
                       (site["tenant"], site["client"], __import__("psycopg").types.json.Jsonb(
                           default_questions(dialect="saudi", brand="تمر", category="تمور",
                                             product="سكري", city="الرياض")))).fetchone()[0]
        c.commit()
    r, q, rid, _ = make(site, storage, monkeypatch, {"crawl": crawl_metrics, "catalog": ok,
                                                     "render": ok})
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        c.execute("update runs set question_set_id = %s where id = %s", (qs, rid))
        c.commit()
    seed_pages(site, storage, rid)
    r.start_run(site["tenant"], rid)
    q.drain()
    r.request_build(site["tenant"], rid)
    q.drain()
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        nums = dict(c.execute(
            "select n.key, coalesce(n.value_num::text, n.value_text) from numbers n join"
            " artefact_versions v on v.id = n.artefact_version_id join artefacts a on"
            " a.id = v.artefact_id where a.run_id = %s and a.kind = 'ai_visibility'", (rid,)))
    assert nums["aivis_captured"] == "0" and nums["aivis_expected"] == "15"
    assert nums["aivis_nonbrand_answers"] == "0"                 # a true count
    for k in ("aivis_nonbrand_mentions", "aivis_brand_mentions", "aivis_cited_domain",
              "aivis_nonbrand_mentions_chatgpt"):
        assert nums[k] == "not_measured", k
    finish_run(site, rid)


def test_rebuild_is_not_swallowed_by_job_dedup(site, storage, monkeypatch):
    """Regression: next-stage job ids were identical across build cycles, so the queue
    dropped a rebuild's chain. InlineQueue dedups on job id exactly like arq."""
    r, q, rid, _ = make(site, storage, monkeypatch, {"crawl": crawl_metrics, "catalog": ok,
                                                     "render": ok})
    seed_pages(site, storage, rid)
    r.start_run(site["tenant"], rid)
    q.drain()
    for _ in range(2):
        r.request_build(site["tenant"], rid)
        q.drain()
    run, _ = state(site, rid)
    with connect(site["app"], tenant_id=site["tenant"]) as c:
        versions = [v for (v,) in c.execute(
            "select v.version from artefact_versions v join artefacts a on a.id = v.artefact_id"
            " where a.run_id = %s and a.kind = 'technical_audit' order by 1", (rid,))]
    assert run[0] == "ready_for_review" and versions == [1, 2]
    finish_run(site, rid)


def test_resume_restarts_a_run_whose_job_was_lost(site, storage, monkeypatch):
    r, q, rid, _ = make(site, storage, monkeypatch, {"crawl": crawl_metrics, "catalog": ok,
                                                     "render": ok})
    seed_pages(site, storage, rid)
    r.start_run(site["tenant"], rid)
    q.drain()
    r.request_build(site["tenant"], rid)
    q.jobs.clear()                                     # the queue "loses" the build chain
    assert state(site, rid)[0][0] == "generating"
    assert r.resume(site["tenant"], rid) == "aivis_score"
    q.drain()
    assert state(site, rid)[0][0] == "ready_for_review"
    finish_run(site, rid)
