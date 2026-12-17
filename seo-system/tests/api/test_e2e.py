"""End to end through the API: create -> measure -> answers -> build -> approve -> deliver.

The queue is the in-process InlineQueue driving the real Runner. Only the
measuring stages are faked (no network in tests); scoring and the report
builder are the real ones, so the provenance rules are exercised for real.
"""
from __future__ import annotations

from dataclasses import dataclass

import psycopg
from fastapi.testclient import TestClient
from psycopg_pool import ConnectionPool

from seo_app.api import create_app
from seo_worker import runner as runner_mod
from seo_worker import stages as stages_mod
from seo_worker.runner import InlineQueue, Runner
from tests.api.conftest import auth, new_key


@dataclass
class WorkerSettings:
    database_url: str
    user_agent: str = "SEOPilotBot/1.0 (+test)"
    renderer_url: str = "http://renderer.test"
    backoff_s: tuple = (30.0, 120.0, 600.0)


def fake_crawl(ctx):
    run = ctx.run
    for i, (ptype, title) in enumerate([("home", "متجر تمر | تمور سعودية فاخرة أونلاين"),
                                        ("product", "تمر سكري")]):
        ctx.conn.execute(
            "insert into pages (tenant_id, run_id, url, status, page_type, title, title_len,"
            " h1_count, lang, dir, canonical_self, viewport) values (%s,%s,%s,200,%s,%s,%s,1,"
            "'ar','rtl',true,true)",
            (run["tenant_id"], run["id"], f"{run['base_url']}p{i}", ptype, title, len(title)))
    ctx.conn.commit()
    return {"planned": 2, "fetched": 2, "blocked": 0, "robots_skipped": 0}


def done(ctx):
    return {}


def test_full_run_through_the_api(world, monkeypatch):
    a = world["a"]
    monkeypatch.setattr(runner_mod, "STAGES", {**stages_mod.STAGES, "crawl": fake_crawl,
                                               "catalog": done, "render": done})
    q = InlineQueue(sleep=lambda s: None)
    q.runner = Runner(WorkerSettings(world["app_dsn"]), q, storage=world["storage"])
    pool = ConnectionPool(world["app_dsn"], min_size=1, max_size=4, open=True)
    app = create_app(world["settings"], queue=q, storage=world["storage"], pool=pool)
    with TestClient(app) as http:
        rid = http.post("/v1/runs", headers=auth(a, key=new_key()),
                        json={"site_id": a["site"]}).json()["run_id"]
        q.drain()                                           # the worker picks the job up
        run = http.get(f"/v1/runs/{rid}", headers=auth(a)).json()
        assert run["run"]["status"] == "awaiting_evidence"
        assert {s["key"]: s["status"] for s in run["stages"]}["aivis_score"] == "awaiting_input"

        for qid, engine, text in [("q1", "chatgpt", "أفضل خيار متجر تمر في الرياض"),
                                  ("q1", "gemini", "جرّب متاجر التمور المحلية"),
                                  ("q2", "chatgpt", "نعم متجر تمر موثوق حسب التقييمات")]:
            r = http.post(f"/v1/runs/{rid}/answers", headers=auth(a, key=new_key()),
                          json={"question_id": qid, "engine": engine, "answer_text": text})
            assert r.status_code == 201, r.text

        assert http.post(f"/v1/runs/{rid}/build", headers=auth(a, key=new_key()),
                         json={}).status_code == 202
        q.drain()
        run = http.get(f"/v1/runs/{rid}", headers=auth(a)).json()
        assert run["run"]["status"] == "ready_for_review", run
        kinds = {x["kind"]: x for x in run["artefacts"]}
        assert set(kinds) == {"technical_audit", "ai_visibility"}
        assert all(x["latest_version"]["build_ok"] for x in kinds.values())
        assert all(x["latest_version"]["status"] == "pending_review" for x in kinds.values())

        # Every number in every artefact has a source (non-negotiable 1).
        for x in kinds.values():
            nums = http.get(f"/v1/artefacts/{x['id']}/versions/1/numbers",
                            headers=auth(a)).json()["items"]
            assert nums and all(n["source_table"] and n["method"].strip() for n in nums)
        ai = {n["key"]: n for n in http.get(
            f"/v1/artefacts/{kinds['ai_visibility']['id']}/versions/1/numbers",
            headers=auth(a)).json()["items"]}
        assert ai["aivis_captured"]["value_num"] == 3 and ai["aivis_expected"]["value_num"] == 4
        assert ai["aivis_nonbrand_mentions"]["value_num"] == 1

        body = http.get(f"/v1/artefacts/{kinds['technical_audit']['id']}/versions/1/body",
                        headers=auth(a))
        assert body.status_code == 200 and 'dir="rtl"' in body.text

        # Nothing is delivered before a human approves every artefact.
        assert http.post(f"/v1/runs/{rid}/deliver", headers=auth(a, key=new_key()),
                         json={"channel": "link"}).status_code == 409
        for x in kinds.values():
            r = http.post("/v1/approvals", headers=auth(a, key=new_key()),
                          json={"artefact_version_id": x["latest_version"]["id"],
                                "decision": "approve", "reviewer_name": "سارة المراجِعة"})
            assert r.status_code == 201, r.text
        d = http.post(f"/v1/runs/{rid}/deliver", headers=auth(a, key=new_key()),
                      json={"channel": "link"})
        assert d.status_code == 200 and d.json()["status"] == "delivered"

    with psycopg.connect(world["admin"]) as c:
        applied = c.execute("select count(*) from approvals a join artefact_versions v on"
                            " v.id = a.artefact_version_id join artefacts f on f.id ="
                            " v.artefact_id where f.run_id = %s and a.applied", (rid,)).fetchone()
        actors = c.execute("select distinct actor_type from audit_events where entity = 'runs'"
                           " and entity_id = %s", (rid,)).fetchall()
    assert applied[0] == 0                                   # v1: nothing is ever applied
    assert {"user", "system"} <= {x[0] for x in actors}
    pool.close()
