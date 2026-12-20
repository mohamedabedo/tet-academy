"""Admin CLI for local runs (the API in Phase 3 drives the same Runner).

  python -m seo_worker.cli seed-client --tenant "..." --client "..." --site URL \
      --brand-terms "a,b" --brand-domain d --market eg --dialect egyptian \
      --category "..." --product "..." --city "..." --reviewer-name "..." --reviewer-email e
  python -m seo_worker.cli run --site-id ID [--inline]
  python -m seo_worker.cli paste-answer --run-id ID --question q1 --engine chatgpt --file f.txt
  python -m seo_worker.cli build --run-id ID [--inline]
  python -m seo_worker.cli show --run-id ID

Tenants and users are created with the migrator DSN (the app role cannot create
tenants); everything else goes through the tenant-scoped app role.
"""
from __future__ import annotations

import argparse
import json
import os
import uuid
from datetime import datetime, timezone

import psycopg
from psycopg.types.json import Jsonb

from seo_app.db import connect
from seo_core.aivis import DEFAULT_ENGINES, default_questions
from seo_gateway.providers import from_env as provider_from_env
from seo_worker.config import Settings
from seo_worker.runner import InlineQueue, Runner, create_run


def _runner(inline: bool) -> tuple[Runner, InlineQueue | None]:
    s = Settings()
    if inline:
        q = InlineQueue()
        r = Runner(s, q, provider=provider_from_env())
        q.runner = r
        return r, q
    from seo_worker.queue import ArqClientQueue
    return Runner(s, ArqClientQueue(s.redis_url)), None


def _tenant_of(table: str, id_: str) -> str:
    with psycopg.connect(os.environ["MIGRATOR_DSN"]) as a:
        row = a.execute(f"select tenant_id from {table} where id = %s", (id_,)).fetchone()
    if not row:
        raise SystemExit(f"{table} {id_} not found")
    return str(row[0])


def seed_client(a):
    with psycopg.connect(os.environ["MIGRATOR_DSN"], autocommit=True) as adm:
        t = adm.execute("select id from tenants where name = %s", (a.tenant,)).fetchone()
        t = t[0] if t else adm.execute("insert into tenants (name, data_region) values (%s, 'me')"
                                       " returning id", (a.tenant,)).fetchone()[0]
        u = adm.execute("select id from users where tenant_id = %s and email = %s",
                        (t, a.reviewer_email)).fetchone()
        u = u[0] if u else adm.execute(
            "insert into users (tenant_id, email, name_ar, role, is_reviewer)"
            " values (%s,%s,%s,'reviewer',true) returning id",
            (t, a.reviewer_email, a.reviewer_name)).fetchone()[0]
    glossary = {"market": a.market, "dialect": a.dialect, "digits": "latn",
                "currency": {"eg": "ج.م", "sa": "ر.س", "ae": "د.إ"}.get(a.market, ""),
                "tz": {"eg": "Africa/Cairo", "sa": "Asia/Riyadh"}.get(a.market, "Asia/Riyadh")}
    with connect(os.environ["DATABASE_URL"], tenant_id=t, user_id=u) as c:
        cl = c.execute("select id from clients where name_ar = %s", (a.client,)).fetchone()
        cl = cl[0] if cl else c.execute(
            "insert into clients (tenant_id, name_ar, brand_terms, brand_domain, glossary,"
            " reviewer_user_id) values (%s,%s,%s,%s,%s,%s) returning id",
            (t, a.client, [x.strip() for x in a.brand_terms.split(",") if x.strip()],
             a.brand_domain, Jsonb(glossary), u)).fetchone()[0]
        s = c.execute("select id from sites where client_id = %s and base_url = %s",
                      (cl, a.site)).fetchone()
        s = s[0] if s else c.execute("insert into sites (tenant_id, client_id, base_url) values"
                                     " (%s,%s,%s) returning id", (t, cl, a.site)).fetchone()[0]
        qs = default_questions(dialect=a.dialect, brand=a.brand_terms.split(",")[0].strip(),
                               category=a.category, product=a.product, city=a.city)
        q = c.execute("insert into question_sets (tenant_id, client_id, name, questions, engines)"
                      " values (%s,%s,%s,%s,%s) returning id",
                      (t, cl, f"default-{a.dialect}", Jsonb(qs), DEFAULT_ENGINES)).fetchone()[0]
        c.commit()
    print(json.dumps({"tenant_id": str(t), "reviewer_user_id": str(u), "client_id": str(cl),
                      "site_id": str(s), "question_set_id": str(q), "questions": qs},
                     ensure_ascii=False, indent=2))


def run(a):
    t = _tenant_of("sites", a.site_id)
    with connect(os.environ["DATABASE_URL"], tenant_id=t) as c:
        u = c.execute("select c.reviewer_user_id from sites s join clients c on c.id = s.client_id"
                      " where s.id = %s", (a.site_id,)).fetchone()[0]
        qs = c.execute("select q.id from question_sets q join sites s on s.client_id = q.client_id"
                       " where s.id = %s order by q.created_at desc limit 1",
                       (a.site_id,)).fetchone()
        rid = create_run(c, tenant_id=t, site_id=a.site_id, requested_by=u,
                         question_set_id=qs[0] if qs else None,
                         idempotency_key=f"cli-{uuid.uuid4()}")
    r, q = _runner(a.inline)
    r.start_run(t, rid)
    print("run_id:", rid)
    if q:
        q.drain()
        show_run(t, rid)


def paste_answer(a):
    t = _tenant_of("runs", a.run_id)
    text = open(a.file, encoding="utf-8").read()
    with connect(os.environ["DATABASE_URL"], tenant_id=t) as c:
        qtext = c.execute("select q->>'question_text' from runs r join question_sets s on s.id ="
                          " r.question_set_id, jsonb_array_elements(s.questions) q where r.id = %s"
                          " and q->>'question_id' = %s", (a.run_id, a.question)).fetchone()
        if not qtext:
            raise SystemExit(f"question {a.question} is not in this run's question set")
        c.execute("insert into ai_answers (tenant_id, run_id, question_id, question_text, engine,"
                  " capture_method, captured_at, answer_text) values (%s,%s,%s,%s,%s,"
                  "'human_paste',%s,%s)",
                  (t, a.run_id, a.question, qtext[0], a.engine, datetime.now(timezone.utc), text))
        c.commit()
    print("captured", a.question, a.engine)


def build(a):
    t = _tenant_of("runs", a.run_id)
    r, q = _runner(a.inline)
    r.request_build(t, a.run_id, a.kinds.split(",") if a.kinds else None)
    if q:
        q.drain()
        show_run(t, a.run_id)


def resume(a):
    t = _tenant_of("runs", a.run_id)
    r, q = _runner(a.inline)
    print("re-enqueued:", r.resume(t, a.run_id))
    if q:
        q.drain()


def show_run(t, rid):
    with connect(os.environ["DATABASE_URL"], tenant_id=t) as c:
        run = c.execute("select status, error_code, (select coalesce(sum(cost_usd), 0) from"
                        " model_calls m where m.run_id = r.id) from runs r where id = %s",
                        (rid,)).fetchone()
        print(f"\nrun {rid}: status={run[0]} error={run[1]} cost_usd={run[2]}")
        for k, st, att, m, ec in c.execute(
                "select key, status, attempt, metrics, error_code from run_stages where run_id = %s"
                " order by array_position(array['crawl','catalog','render','aivis_score',"
                "'model_analysis','build'], key)", (rid,)).fetchall():
            print(f"  {k:15} {st:15} attempt={att} {ec or ''} {json.dumps(m or {}, ensure_ascii=False)[:160]}")
        for row in c.execute("select purpose, model, status, attempt, input_tokens, cached_tokens,"
                             " output_tokens, cost_usd, latency_ms from model_calls where run_id = %s"
                             " order by created_at", (rid,)).fetchall():
            print("  model_call  {} {} {} attempt={} in={} cached={} out={} ${} {}ms".format(*row))


def show(a):
    show_run(_tenant_of("runs", a.run_id), a.run_id)


def main():
    ap = argparse.ArgumentParser(prog="seo_worker.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("seed-client")
    for f in ("tenant", "client", "site", "brand-terms", "brand-domain", "market", "dialect",
              "category", "product", "city", "reviewer-name", "reviewer-email"):
        p.add_argument(f"--{f}", required=True)
    p.set_defaults(fn=seed_client)
    p = sub.add_parser("run"); p.add_argument("--site-id", required=True)
    p.add_argument("--inline", action="store_true"); p.set_defaults(fn=run)
    p = sub.add_parser("paste-answer")
    for f in ("run-id", "question", "engine", "file"):
        p.add_argument(f"--{f}", required=True)
    p.set_defaults(fn=paste_answer)
    p = sub.add_parser("build"); p.add_argument("--run-id", required=True)
    p.add_argument("--kinds", help="comma list: technical_audit,ai_visibility,content_brief")
    p.add_argument("--inline", action="store_true"); p.set_defaults(fn=build)
    p = sub.add_parser("resume"); p.add_argument("--run-id", required=True)
    p.add_argument("--inline", action="store_true"); p.set_defaults(fn=resume)
    p = sub.add_parser("show"); p.add_argument("--run-id", required=True); p.set_defaults(fn=show)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
