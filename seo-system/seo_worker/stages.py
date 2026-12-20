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
from decimal import Decimal

import httpx
from psycopg.types.json import Jsonb

from seo_core import rules
from seo_core.aivis import domains_in, score_answer
from seo_core.catalog import catalog_page, needs_render
from seo_core.crawl import BotProtection, Crawler, crawl, plan_crawl
from seo_core.model_text import MACROS, ModelTextError, strip_digits, to_blocks
from seo_core.render_gap import render_gap
from seo_core.report import BuildError, build_report
from seo_gateway.gateway import Gateway, GatewayError, facts_block, numeric_facts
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
    provider: object = None   # seo_gateway Provider; None = no model configured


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


# ------------------------------------------------------------------ model analysis
DEFAULT_KINDS = ("technical_audit", "ai_visibility", "content_brief")
REGISTER = {"saudi": "saudi", "egyptian": "egyptian", "msa": "msa"}


def requested_kinds(conn, run_id) -> set[str]:
    """POST /v1/runs/{id}/build may ask for some kinds only; default is every kind."""
    req = conn.execute("select metrics->'requested_kinds' from run_stages where run_id = %s"
                       " and key = 'build'", (run_id,)).fetchone()
    return set(req[0]) if req and req[0] else set(DEFAULT_KINDS)


def _model_facts(conn, run) -> list[dict]:
    rows = nc.compute(conn, run["id"], nc.TECHNICAL + nc.RULES)
    if run["question_set_id"]:
        rows += nc.compute(conn, run["id"], nc.AI_VISIBILITY)
    return rows


def _client(run, platform) -> dict:
    g = run["glossary"] or {}
    return {"name": run["name_ar"], "site": run["base_url"], "platform": platform,
            "market": g.get("market"), "register": REGISTER.get(g.get("dialect"), "msa"),
            "currency": g.get("currency")}


def _packed(r, rows) -> dict:
    """What the build stage needs from one model call: text blocks whose numbers are
    keys, the keys, and the values the model saw (rechecked at build time)."""
    units = {x["key"]: x["unit"] for x in rows}
    blocks, keys = to_blocks(r.output["text"], r.output["claims"], numeric_facts(rows), units)
    return {"blocks": blocks, "keys": keys, "numbers": r.numbers,
            "model_call_id": r.model_call_id, "prompt_version_id": r.prompt_version_id,
            "prompt": f"{r.key} v{r.prompt_version}", "attempts": r.attempts,
            "cost_usd": str(r.cost_usd)}


def stage_model_analysis(ctx: Ctx) -> dict:
    """Model-written sections, all through the gateway (non-negotiable 3):
    technical_audit -> `analysis` (business reading of the facts);
    content_brief -> `extract_facts` (store topics from page titles, Haiku-class)
                     then `brief`. The text is only kept after the claims check."""
    run, conn = ctx.run, ctx.conn
    kinds = requested_kinds(conn, run["id"])
    wants_analysis = "technical_audit" in kinds
    wants_brief = "content_brief" in kinds and bool(run["question_set_id"])
    if not (wants_analysis or wants_brief):
        return {"skipped": "no model-written kind requested"}
    if ctx.provider is None:
        return {"skipped": "provider_not_configured"}

    platform = conn.execute("select coalesce(platform, 'custom') from sites where id = %s",
                            (run["site_id"],)).fetchone()[0]
    rows = _model_facts(conn, run)
    facts, numbers = facts_block(rows, nc.LABELS_AR, _client(run, platform)), numeric_facts(rows)
    gw = Gateway(conn, ctx.provider, tenant_id=run["tenant_id"], run_id=run["id"],
                 storage=ctx.storage)
    out: dict = {}
    try:
        if wants_analysis:
            r = gw.call("analysis", facts=facts, numbers=numbers, user=(
                "Write the analytical reading section of this store's technical SEO audit, "
                "following your instructions and the structure given. Return JSON."))
            out["analysis"] = _packed(r, rows)
        if wants_brief:
            titles = conn.execute(
                "select distinct title from pages where run_id = %s and status = 200"
                " and page_type in ('category','product') and coalesce(title, '') <> ''"
                " order by title limit 60",
                (run["id"],)).fetchall()
            pages = "\n".join(f"- {strip_digits(t[0])}" for t in titles if strip_digits(t[0]))
            topics = gw.call("extract_facts", purpose="extract_facts:topics",
                             user="PAGES:\n" + (pages or "- (no category or product pages found)"))
            out["topics"] = _packed(topics, rows)
            qs = conn.execute("select questions from question_sets where id = %s",
                              (run["question_set_id"],)).fetchone()[0]
            nonbrand = "\n".join(f"- {q['question_text']}" for q in qs if not q.get("is_brand"))
            r = gw.call("brief", facts=facts, numbers=numbers, user=(
                "TOPICS (extracted from the store's pages):\n" + topics.output["text"]
                + "\n\nQUESTIONS (non-brand shopper questions we measure in AI engines):\n"
                + nonbrand + "\n\nWrite the content brief following your instructions. Return JSON."))
            out["brief"] = _packed(r, rows)
    except GatewayError as e:
        raise StageError(e.code, e.detail, retryable=e.retryable) from e
    except ModelTextError as e:
        raise StageError("claims_invalid", str(e), retryable=False) from e
    out["cost_usd"] = str(gw.spent())
    return out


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


def build_artefact(ctx: Ctx, kind: str, template: str, numbers: list[dict], context: dict, *,
                   dynamic_keys=(), produced_by: str = BUILDER, prompt_version_id=None,
                   model_call_id=None, commit: bool = True) -> dict:
    """Build one artefact version. The version, its body and every numbers row it uses
    are written in ONE transaction: a version can never exist without its provenance.
    Model-written text arrives as blocks whose numbers are keys (`dynamic_keys`); the
    version records which prompt version and model call wrote it."""
    run, conn = ctx.run, ctx.conn
    digits = (run["glossary"] or {}).get("digits", "latn")
    artefact_id, version = _new_version(conn, run, kind)
    try:
        body = build_report(MACROS + template, numbers, context=context, digits=digits,
                            dynamic_keys=dynamic_keys)
        ok, err = True, None
    except BuildError as e:
        body, ok, err = f"<!-- {e} -->", False, str(e)
    key, _ = ctx.storage.put(conn, tenant_id=run["tenant_id"], run_id=run["id"],
                             name=f"artefacts/{kind}/v{version}.html", data=body.encode(),
                             mime="text/html")
    vid = conn.execute(
        "insert into artefact_versions (tenant_id, artefact_id, version, render_format, body_ref,"
        " produced_by, prompt_version_id, model_call_id, build_ok, build_error)"
        " values (%s,%s,%s,'html',%s,%s,%s,%s,%s,%s) returning id",
        (run["tenant_id"], artefact_id, version, key, produced_by, prompt_version_id,
         model_call_id, ok, err)).fetchone()[0]
    if ok:
        used = set(__import__("re").findall(r"\{\{\s*num:([a-z0-9_.]+)\s*\}\}", template))
        used |= set(dynamic_keys)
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
    if commit:
        conn.commit()
    return {"kind": kind, "artefact_id": str(artefact_id), "version": version,
            "version_id": str(vid), "build_ok": ok, "error": err}


def _model_output(conn, run_id) -> dict:
    row = conn.execute("select status, metrics from run_stages where run_id = %s and"
                       " key = 'model_analysis'", (run_id,)).fetchone()
    return (row[1] or {}) if row and row[0] in ("done", "skipped") else {}


def _recheck(part: dict, rows: list[dict]) -> None:
    """The values the model saw must still be the values we inject (a rescore between
    the two stages would otherwise put an old number under a new sentence)."""
    now = {r["key"]: r["value_num"] for r in rows}
    stale = [k for k, v in part["numbers"].items()
             if now.get(k) is None or Decimal(v) != Decimal(now[k]).normalize()]
    if stale:
        raise StageError("claims_invalid", f"facts changed after the model wrote them: {stale};"
                         " rebuild to regenerate", False)


def stage_build(ctx: Ctx) -> dict:
    run, conn = ctx.run, ctx.conn
    meta = nc.run_meta(conn, run["id"])
    site = conn.execute("select coalesce(platform, 'custom') from sites where id = %s",
                        (run["site_id"],)).fetchone()[0]
    base_ctx = {"client_name": run["name_ar"], "site_url": run["base_url"], "platform": site,
                "rules_version": rules.VERSION}
    kinds = requested_kinds(conn, run["id"])
    model = _model_output(conn, run["id"])
    results = []
    if "technical_audit" in kinds:
        rows = nc.compute(conn, run["id"], nc.TECHNICAL + nc.RULES)
        analysis = model.get("analysis")
        if analysis:
            _recheck(analysis, _model_facts(conn, run))
            rows = _model_facts(conn, run)        # the analysis may cite AI-visibility keys
        results.append(build_artefact(
            ctx, "technical_audit", (TEMPLATES / "technical_audit.html.j2").read_text(),
            meta + rows,
            {**base_ctx, "examples": _examples(conn, run["id"]),
             "analysis": analysis["blocks"] if analysis else None},
            dynamic_keys=analysis["keys"] if analysis else (),
            prompt_version_id=analysis["prompt_version_id"] if analysis else None,
            model_call_id=analysis["model_call_id"] if analysis else None))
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
    brief = model.get("brief")
    if "content_brief" in kinds and brief:
        rows = _model_facts(conn, run)
        _recheck(brief, rows)
        topics = model.get("topics") or {}
        results.append(build_artefact(
            ctx, "content_brief", (TEMPLATES / "content_brief.html.j2").read_text(), meta + rows,
            {**base_ctx, "brief": brief["blocks"], "topics": topics.get("blocks"),
             "prompt_label": brief["prompt"]},
            dynamic_keys=sorted(set(brief["keys"]) | set(topics.get("keys") or [])),
            produced_by="model:brief", prompt_version_id=brief["prompt_version_id"],
            model_call_id=brief["model_call_id"]))
    failed = [r for r in results if not r["build_ok"]]
    if failed:
        raise StageError("unbound_placeholder", "; ".join(r["error"] for r in failed), False)
    skipped = model.get("skipped")
    return {"artefacts": results, **({"model_skipped": skipped} if skipped else {})}


STAGES = {
    "crawl": stage_crawl, "catalog": stage_catalog, "render": stage_render,
    "aivis_score": stage_aivis_score, "model_analysis": stage_model_analysis,
    "build": stage_build,
}
