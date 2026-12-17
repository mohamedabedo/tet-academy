"""Pipeline stages. Each is idempotent: running it again for the same run
overwrites its own outputs by natural key (pages (run_id, url), render_gaps
(run_id, page_id), evidence (tenant, storage_key)), so a retry never duplicates.

Stages call seo_core (pure logic) and persist results. No stage calls an LLM:
model work goes through seo_gateway only (non-negotiable 3).
"""
from __future__ import annotations

import json
import math
import pathlib
from dataclasses import dataclass

import httpx
from psycopg.types.json import Jsonb

from seo_core import rules
from seo_core.aivis import domains_in, score_answer
from seo_core.catalog import catalog_page, needs_render
from seo_core.crawl import BotProtection, Crawler, crawl, plan_crawl
from seo_core.render_gap import render_gap
from seo_core.report import BuildError, build_report
from seo_worker import numbers_catalog as nc
from seo_worker.storage import Storage

TEMPLATES = pathlib.Path(__file__).resolve().parents[1] / "seo_core" / "templates"
BUILDER = "builder:v1"


class StageError(Exception):
    def __init__(self, code: str, detail: str, retryable: bool = True):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.retryable = code, detail, retryable


@dataclass
class Ctx:
    conn: object          # tenant-scoped psycopg connection
    storage: Storage
    settings: object
    run: dict             # runs row joined with site/client fields


def load_run(conn, run_id) -> dict:
    cur = conn.execute(
        "select r.id, r.tenant_id, r.site_id, r.status, r.question_set_id, s.base_url,"
        " s.platform, s.crawl_policy, c.id as client_id, c.name_ar, c.brand_terms,"
        " c.brand_domain, c.glossary"
        " from runs r join sites s on s.id = r.site_id join clients c on c.id = s.client_id"
        " where r.id = %s", (run_id,))
    row = cur.fetchone()
    if row is None:
        raise StageError("not_found", f"run {run_id} not visible to this tenant", False)
    return dict(zip([c.name for c in cur.description], row))


def _page_name(url: str) -> str:
    import hashlib
    return "pages/" + hashlib.sha256(url.encode()).hexdigest()[:24] + ".html"


# ------------------------------------------------------------------ crawl
def stage_crawl(ctx: Ctx) -> dict:
    run, conn = ctx.run, ctx.conn
    policy = run["crawl_policy"] or {}
    if policy.get("respect_robots") is False:
        # Policy can tighten, never loosen: robots.txt is always obeyed (non-negotiable 5).
        policy = {**policy, "respect_robots": True}
    crawler = Crawler(ctx.settings.user_agent)
    try:
        plan = plan_crawl(crawler, run["base_url"], int(policy.get("max_pages", 60)))
    except BotProtection as e:
        _record_blocked(ctx, e.url, e.status)
        return {"planned": 1, "fetched": 0, "blocked": 1, "robots_skipped": 0,
                "stopped": "bot_protection"}
    except Exception as e:
        code = getattr(e, "code", "site_unreachable")
        raise StageError(code, str(e), getattr(e, "retryable", True)) from e

    if not run["platform"]:
        conn.execute("update sites set platform = %s where id = %s", (plan.platform, run["site_id"]))
    fetched = blocked = 0
    for res in crawl(crawler, plan, float(policy.get("delay_s", 0.6))):
        evidence_key = None
        if res.body:
            evidence_key, _ = ctx.storage.put(conn, tenant_id=run["tenant_id"], run_id=run["id"],
                                              name=_page_name(res.url), data=res.body,
                                              mime="text/html", compress=True)
        conn.execute(
            "insert into pages (tenant_id, run_id, url, final_url, status, redirect_chain,"
            " bytes_html, ttfb_ms, blocked_by_bot_protection, evidence_html_ref)"
            " values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
            " on conflict (run_id, url) do update set final_url = excluded.final_url,"
            " status = excluded.status, redirect_chain = excluded.redirect_chain,"
            " bytes_html = excluded.bytes_html, ttfb_ms = excluded.ttfb_ms,"
            " blocked_by_bot_protection = excluded.blocked_by_bot_protection,"
            " evidence_html_ref = excluded.evidence_html_ref",
            (run["tenant_id"], run["id"], res.url, res.final_url, res.status,
             Jsonb(res.redirect_chain), res.bytes_html, res.ttfb_ms,
             res.blocked_by_bot_protection, evidence_key))
        conn.execute("insert into page_facts (tenant_id, run_id, page_id, key, value_text, method)"
                     " select %s, %s, id, 'http.headers', %s, 'header' from pages"
                     " where run_id = %s and url = %s and not exists (select 1 from page_facts f"
                     " where f.page_id = pages.id and f.key = 'http.headers')",
                     (run["tenant_id"], run["id"], json.dumps(_kept_headers(res.headers)),
                      run["id"], res.url))
        conn.commit()                       # resume-safe: each page is durable on its own
        fetched += 1
        blocked += int(res.blocked_by_bot_protection)
    return {"planned": len(plan.urls) + plan.alt_budget, "fetched": fetched, "blocked": blocked,
            "robots_skipped": plan.skipped_by_robots, "platform": plan.platform,
            "canonical_base": plan.canonical_base, "alt_lang": plan.alt_lang,
            "crawl_delay": plan.robots.crawl_delay,
            "stopped": "bot_protection" if blocked else None}


_KEEP = ("content-type", "x-robots-tag", "cache-control", "content-language", "server",
         "cf-cache-status", "link", "vary")


def _kept_headers(h: dict) -> dict:
    return {k: v for k, v in h.items() if k in _KEEP}


def _record_blocked(ctx: Ctx, url: str, status):
    ctx.conn.execute(
        "insert into pages (tenant_id, run_id, url, status, blocked_by_bot_protection)"
        " values (%s,%s,%s,%s,true) on conflict (run_id, url) do update"
        " set blocked_by_bot_protection = true, status = excluded.status",
        (ctx.run["tenant_id"], ctx.run["id"], url, status))
    ctx.conn.commit()


# ------------------------------------------------------------------ catalog
def stage_catalog(ctx: Ctx) -> dict:
    run, conn = ctx.run, ctx.conn
    platform = conn.execute("select platform from sites where id = %s",
                            (run["site_id"],)).fetchone()[0] or "custom"
    rows = conn.execute(
        "select id, url, final_url, evidence_html_ref, (select value_text from page_facts f where"
        " f.page_id = p.id and f.key = 'http.headers' limit 1) from pages p"
        " where run_id = %s and status = 200 and not blocked_by_bot_protection"
        " and evidence_html_ref is not null", (run["id"],)).fetchall()
    flagged = 0
    for page_id, url, final_url, ref, headers in rows:
        html = ctx.storage.get(ref).decode("utf-8", errors="replace")
        page, facts = catalog_page(url, final_url, json.loads(headers or "{}"), html, platform,
                                   scope=run["base_url"])
        conn.execute(
            "update pages set page_type=%(page_type)s, lang=%(lang)s, dir=%(dir)s,"
            " title=%(title)s, title_len=%(title_len)s, meta_description=%(meta_description)s,"
            " desc_len=%(desc_len)s, h1_count=%(h1_count)s, h2_count=%(h2_count)s,"
            " canonical=%(canonical)s, canonical_self=%(canonical_self)s,"
            " meta_robots=%(meta_robots)s, noindex=%(noindex)s, viewport=%(viewport)s,"
            " jsonld_types=%(jsonld_types)s, jsonld_error=%(jsonld_error)s,"
            " internal_links=%(internal_links)s, external_links=%(external_links)s,"
            " words_server=%(words_server)s, arabic_share=%(arabic_share)s where id=%(id)s",
            {**page, "id": page_id})
        # idempotent: replace this page's catalogue facts (keep the crawl's header fact)
        conn.execute("delete from page_facts where page_id = %s and key <> 'http.headers'",
                     (page_id,))
        if needs_render(page, facts):
            facts.append({"key": "render.candidate", "value_num": 1, "value_text": None,
                          "unit": None, "method": "server_signals"})
            flagged += 1
        with conn.cursor() as cur:
            cur.executemany(
                "insert into page_facts (tenant_id, run_id, page_id, key, value_text, value_num,"
                " unit, method, evidence_ref) values (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [(run["tenant_id"], run["id"], page_id, f["key"], f["value_text"],
                  f["value_num"], f["unit"], f["method"], ref) for f in facts])
        conn.commit()
    return {"catalogued": len(rows), "render_candidates": flagged, "platform": platform}


# ------------------------------------------------------------------ render
def render_targets(conn, run_id) -> list[tuple]:
    """Flagged pages first, plus the home page and one product page as a baseline,
    capped at RENDER_SHARE_MAX of fetched pages (at least the two baselines)."""
    pages = conn.execute(
        "select p.id, coalesce(p.final_url, p.url), p.page_type, p.evidence_html_ref,"
        " exists (select 1 from page_facts f where f.page_id = p.id and f.key = 'render.candidate')"
        " from pages p where run_id = %s and status = 200 and not blocked_by_bot_protection"
        " and evidence_html_ref is not null order by p.created_at", (run_id,)).fetchall()
    cap = max(2, math.floor(len(pages) * rules.RENDER_SHARE_MAX))
    flagged = [p for p in pages if p[4]]
    home = [p for p in pages if p[2] == "home"][:1]
    product = [p for p in pages if p[2] == "product"][:1]
    chosen = list({p[0]: p for p in home + product + flagged}.values())
    return chosen[:cap]


def stage_render(ctx: Ctx) -> dict:
    run, conn = ctx.run, ctx.conn
    targets = render_targets(conn, run["id"])
    done = failed = 0
    with httpx.Client(timeout=90) as http:
        for page_id, url, _ptype, ref, _flag in targets:
            try:
                r = http.post(f"{ctx.settings.renderer_url}/render",
                              json={"url": url, "user_agent": ctx.settings.user_agent})
            except httpx.HTTPError as e:
                raise StageError("stage_failed", f"renderer unreachable: {e}") from e
            if r.status_code != 200:
                failed += 1
                continue
            out = r.json()
            if out.get("status") in (403, 429, 503):
                failed += 1          # never retried around protection
                continue
            server_html = ctx.storage.get(ref).decode("utf-8", errors="replace")
            gap = render_gap(url, server_html, out)
            ctx.storage.put(conn, tenant_id=run["tenant_id"], run_id=run["id"],
                            name=_page_name(url).replace("pages/", "rendered/"),
                            data=out["html"].encode(), mime="text/html", compress=True)
            conn.execute(
                "insert into render_gaps (tenant_id, run_id, page_id, server_words, rendered_words,"
                " server_internal_links, rendered_internal_links, requests, bytes_measurable,"
                " bytes_note) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                " on conflict (run_id, page_id) do update set server_words=excluded.server_words,"
                " rendered_words=excluded.rendered_words,"
                " server_internal_links=excluded.server_internal_links,"
                " rendered_internal_links=excluded.rendered_internal_links,"
                " requests=excluded.requests, bytes_measurable=excluded.bytes_measurable,"
                " bytes_note=excluded.bytes_note, measured_at=now()",
                (run["tenant_id"], run["id"], page_id, gap["server_words"], gap["rendered_words"],
                 gap["server_internal_links"], gap["rendered_internal_links"], gap["requests"],
                 gap["bytes_measurable"], gap["bytes_note"]))
            conn.commit()
            done += 1
    return {"targets": len(targets), "rendered": done, "failed": failed}


# ------------------------------------------------------------------ aivis
def stage_aivis_score(ctx: Ctx) -> dict:
    """(Re)score every captured answer with string_match_v1. Deterministic and idempotent."""
    run, conn = ctx.run, ctx.conn
    answers = conn.execute("select id, answer_text from ai_answers where run_id = %s",
                           (run["id"],)).fetchall()
    mentioned = 0
    for aid, text in answers:
        s = score_answer(text, list(run["brand_terms"] or []), run["brand_domain"])
        conn.execute("update ai_answers set brand_mentioned=%s, brand_terms_matched=%s,"
                     " brand_cited_domain=%s, domains_seen=%s, answer_words=%s, scored_by=%s"
                     " where id=%s",
                     (s["brand_mentioned"], s["brand_terms_matched"], s["brand_cited_domain"],
                      s["domains_seen"], s["answer_words"], s["scored_by"], aid))
        mentioned += int(s["brand_mentioned"])
    conn.commit()
    return {"answers": len(answers), "mentioned": mentioned}


# ------------------------------------------------------------------ build
def _examples(conn, run_id) -> dict:
    def q(sql):
        cur = conn.execute(sql, {"run": run_id, "max": rules.TITLE_MAX})
        cols = [c.name for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    ok = "run_id = %(run)s and status = 200 and not blocked_by_bot_protection"
    return {
        "title_long": q(f"select coalesce(final_url, url) url, title from pages where {ok}"
                        " and title_len > %(max)s order by title_len desc limit 5"),
        "h1_issue": q(f"select coalesce(final_url, url) url from pages where {ok}"
                      " and h1_count <> 1 order by url limit 5"),
        "canonical_other": q(f"select coalesce(final_url, url) url, canonical from pages"
                             f" where {ok} and canonical_self = false limit 5"),
    }


def _new_version(conn, run, kind: str) -> tuple:
    art = conn.execute("select id from artefacts where run_id = %s and kind = %s and deleted_at"
                       " is null", (run["id"], kind)).fetchone()
    if art is None:
        art = conn.execute("insert into artefacts (tenant_id, run_id, kind) values (%s,%s,%s)"
                           " returning id", (run["tenant_id"], run["id"], kind)).fetchone()
    nxt = conn.execute("select coalesce(max(version), 0) + 1 from artefact_versions where"
                       " artefact_id = %s", (art[0],)).fetchone()[0]
    return art[0], nxt


def build_artefact(ctx: Ctx, kind: str, template: str, numbers: list[dict], context: dict) -> dict:
    """Build one artefact version. The version, its body and every numbers row it uses
    are written in ONE transaction: a version can never exist without its provenance."""
    run, conn = ctx.run, ctx.conn
    digits = (run["glossary"] or {}).get("digits", "latn")
    artefact_id, version = _new_version(conn, run, kind)
    try:
        body = build_report(template, numbers, context=context, digits=digits)
        ok, err = True, None
    except BuildError as e:
        body, ok, err = f"<!-- {e} -->", False, str(e)
    key, _ = ctx.storage.put(conn, tenant_id=run["tenant_id"], run_id=run["id"],
                             name=f"artefacts/{kind}/v{version}.html", data=body.encode(),
                             mime="text/html")
    vid = conn.execute(
        "insert into artefact_versions (tenant_id, artefact_id, version, render_format, body_ref,"
        " produced_by, build_ok, build_error) values (%s,%s,%s,'html',%s,%s,%s,%s) returning id",
        (run["tenant_id"], artefact_id, version, key, BUILDER, ok, err)).fetchone()[0]
    if ok:
        used = set(__import__("re").findall(r"\{\{\s*num:([a-z0-9_.]+)\s*\}\}", template))
        with conn.cursor() as cur:
            cur.executemany(
                "insert into numbers (tenant_id, artefact_version_id, key, value_num, value_text,"
                " unit, source_table, source_id, source_query, method, measured_at, evidence_ref)"
                " values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [(run["tenant_id"], vid, n["key"], n["value_num"], n["value_text"], n["unit"],
                  n["source_table"], n["source_id"], n["source_query"], n["method"],
                  n["measured_at"], n.get("evidence_ref")) for n in numbers if n["key"] in used])
    conn.execute("insert into audit_events (tenant_id, actor_type, entity, entity_id, action, detail)"
                 " values (%s, 'system', 'artefact_versions', %s, %s, %s)",
                 (run["tenant_id"], str(vid), "build.ok" if ok else "build.failed",
                  Jsonb({"kind": kind, "version": version, "error": err})))
    conn.commit()
    return {"kind": kind, "version": version, "version_id": str(vid), "build_ok": ok, "error": err}


def stage_build(ctx: Ctx) -> dict:
    run, conn = ctx.run, ctx.conn
    meta = nc.run_meta(conn, run["id"])
    site = conn.execute("select coalesce(platform, 'custom') from sites where id = %s",
                        (run["site_id"],)).fetchone()[0]
    base_ctx = {"client_name": run["name_ar"], "site_url": run["base_url"], "platform": site,
                "rules_version": rules.VERSION}
    # POST /v1/runs/{id}/build may ask for some kinds only; default is every kind.
    req = conn.execute("select metrics->'requested_kinds' from run_stages where run_id = %s"
                       " and key = 'build'", (run["id"],)).fetchone()
    kinds = set(req[0]) if req and req[0] else {"technical_audit", "ai_visibility"}
    results = []
    if "technical_audit" in kinds:
        results.append(build_artefact(
            ctx, "technical_audit", (TEMPLATES / "technical_audit.html.j2").read_text(),
            meta + nc.compute(conn, run["id"], nc.TECHNICAL + nc.RULES),
            {**base_ctx, "examples": _examples(conn, run["id"])}))
    if run["question_set_id"] and "ai_visibility" in kinds:
        texts = [r[0] for r in conn.execute(
            f"select answer_text from ({nc.LATEST_ANSWERS}) a", {"run": run["id"]}).fetchall()]
        competitors = sorted({d for t in texts for d in domains_in(t)})[:15]
        questions = conn.execute("select questions from question_sets where id = %s",
                                 (run["question_set_id"],)).fetchone()[0]
        results.append(build_artefact(
            ctx, "ai_visibility", (TEMPLATES / "ai_visibility.html.j2").read_text(),
            meta + nc.compute(conn, run["id"], nc.AI_VISIBILITY),
            {**base_ctx, "competitors": competitors, "questions": questions}))
    failed = [r for r in results if not r["build_ok"]]
    if failed:
        raise StageError("unbound_placeholder", "; ".join(r["error"] for r in failed), False)
    return {"artefacts": results}


STAGES = {
    "crawl": stage_crawl, "catalog": stage_catalog, "render": stage_render,
    "aivis_score": stage_aivis_score, "build": stage_build,
}
