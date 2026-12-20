"""Contract tests for API v1: one or more per endpoint and per error code the API returns."""
from __future__ import annotations

import json
import time
import uuid

import jwt
import psycopg
import pytest

from tests.api.conftest import SECRET, auth, new_key

PROBLEM = "application/problem+json"


def assert_problem(resp, status: int, code: str):
    assert resp.status_code == status, resp.text
    assert resp.headers["content-type"].startswith(PROBLEM)
    body = resp.json()
    assert body["code"] == code and body["status"] == status
    assert body["type"] == "/errors/" + code.replace("_", "-")
    assert body["title"] and body["trace_id"] == resp.headers["x-trace-id"]
    assert isinstance(body["detail"], dict)
    return body


def built_run(w, t: dict, *, status="ready_for_review", build_ok=True, kinds=("technical_audit",),
              body=b"<html><body>report</body></html>") -> dict:
    """A run with built artefacts, written directly (the builder is tested elsewhere)."""
    with psycopg.connect(w["admin"], autocommit=True) as a:
        rid = a.execute("insert into runs (tenant_id, site_id, requested_by, status,"
                        " question_set_id) values (%s,%s,%s,%s,%s) returning id",
                        (t["tenant"], t["site"], t["reviewer"], status,
                         t["question_set"])).fetchone()[0]
        for k in ("crawl", "catalog", "render", "aivis_score", "model_analysis", "build"):
            a.execute("insert into run_stages (tenant_id, run_id, key, status) values"
                      " (%s,%s,%s,'done')", (t["tenant"], rid, k))
        out = {"run": str(rid), "artefacts": {}}
        for kind in kinds:
            aid = a.execute("insert into artefacts (tenant_id, run_id, kind) values (%s,%s,%s)"
                            " returning id", (t["tenant"], rid, kind)).fetchone()[0]
            ref = f"t/{t['tenant']}/run/{rid}/{kind}.html"
            w["storage"].s3.put_object(Bucket="api-test", Key=ref, Body=body)
            vid = a.execute("insert into artefact_versions (tenant_id, artefact_id, version,"
                            " render_format, body_ref, produced_by, build_ok, build_error) values"
                            " (%s,%s,1,'html',%s,'report_builder',%s,%s) returning id",
                            (t["tenant"], aid, ref, build_ok,
                             None if build_ok else "unbound_placeholder: x")).fetchone()[0]
            a.execute("insert into numbers (tenant_id, artefact_version_id, key, value_num, unit,"
                      " source_table, source_query, method, measured_at) values"
                      " (%s,%s,'pages_crawled',45,null,'pages','select count(*) ...',"
                      "'sql_aggregate',now())", (t["tenant"], vid))
            out["artefacts"][kind] = {"id": str(aid), "version_id": str(vid), "ref": ref}
    return out


# ============================================================ auth & errors
def test_health_is_public(world):
    assert world["client"].get("/health").json() == {"ok": True}


@pytest.mark.parametrize("headers,reason", [
    ({}, "missing_token"),
    ({"Authorization": "Bearer nope"}, "invalid_token"),
])
def test_unauthorized_without_valid_token(world, headers, reason):
    body = assert_problem(world["client"].get("/v1/me", headers=headers), 401, "unauthorized")
    assert body["detail"]["reason"] == reason


def test_expired_and_wrong_key_tokens_are_rejected(world):
    a = world["a"]
    expired = jwt.encode({"tenant_id": a["tenant"], "user_id": a["reviewer"], "exp": 1},
                         SECRET, algorithm="HS256")
    forged = jwt.encode({"tenant_id": a["tenant"], "user_id": a["reviewer"],
                         "exp": int(time.time()) + 60}, "another-secret-" + "y" * 32,
                        algorithm="HS256")
    for tok in (expired, forged):
        assert_problem(world["client"].get("/v1/me", headers={"Authorization": f"Bearer {tok}"}),
                       401, "unauthorized")


def test_token_for_a_user_of_another_tenant_is_unauthorized(world):
    from seo_app.auth import issue_token
    a, b = world["a"], world["b"]
    tok = issue_token(SECRET, tenant_id=a["tenant"], user_id=b["reviewer"])  # user not in A
    body = assert_problem(world["client"].get("/v1/me", headers={"Authorization": f"Bearer {tok}"}),
                          401, "unauthorized")
    assert body["detail"]["reason"] == "unknown_user"


def test_me(world):
    a = world["a"]
    me = world["client"].get("/v1/me", headers=auth(a)).json()
    assert me["id"] == a["reviewer"] and me["is_reviewer"] is True and me["tenant_id"] == a["tenant"]


def test_unknown_route_and_bad_body_are_problems(world):
    a = world["a"]
    assert_problem(world["client"].get("/v1/nothing", headers=auth(a)), 404, "not_found")
    body = assert_problem(world["client"].post("/v1/runs", headers=auth(a, key=new_key()),
                                               content="{not json"), 400, "invalid_request")
    assert body["detail"]["errors"]


def test_every_code_has_status_and_arabic_title():
    from seo_app.errors import CODES
    mandatory = {"invalid_url", "site_unreachable", "robots_disallow", "run_already_active",
                 "unbound_placeholder", "evidence_missing", "stage_failed", "quota_exceeded",
                 "approval_requires_reviewer", "artefact_not_ready"}
    assert mandatory <= set(CODES)
    for code, (status, title) in CODES.items():
        assert 400 <= status < 600
        assert any("\u0600" <= ch <= "\u06ff" for ch in title), code


# ============================================================ clients
def test_clients_lists_only_own_tenant(world):
    a, b = world["a"], world["b"]
    items = world["client"].get("/v1/clients", headers=auth(a)).json()["items"]
    assert [c["id"] for c in items] == [a["client"]]
    assert items[0]["sites"][0]["id"] == a["site"] and items[0]["last_run"] is None
    assert b["client"] not in {c["id"] for c in items}


# ============================================================ runs
def test_create_run_by_site_enqueues_start_after_commit(world):
    a, q = world["a"], world["queue"]
    r = world["client"].post("/v1/runs", headers=auth(a, key=new_key()),
                             json={"site_id": a["site"]})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "queued" and body["poll_url"] == f"/v1/runs/{body['run_id']}"
    assert q.jobs[-1] == ("start_run", (a["tenant"], body["run_id"]), f"{body['run_id']}:start")
    run = world["client"].get(body["poll_url"], headers=auth(a)).json()
    assert run["run"]["status"] == "queued"
    assert [s["key"] for s in run["stages"]] == ["crawl", "catalog", "render", "aivis_score",
                                                 "model_analysis", "build"]
    assert run["evidence"] == {"questions": 2, "engines": ["chatgpt", "gemini"], "expected": 4,
                               "captured": 0}
    assert run["actions"]["can_cancel"] is True


def test_create_run_by_url_creates_the_site_once(world):
    a = world["a"]
    url = f"https://{uuid.uuid4().hex[:6]}.example.sa/store-x"
    r1 = world["client"].post("/v1/runs", headers=auth(a, key=new_key()),
                              json={"url": url, "client_id": a["client"]})
    assert r1.status_code == 202, r1.text
    world["client"].post(f"/v1/runs/{r1.json()['run_id']}/cancel", headers=auth(a))
    r2 = world["client"].post("/v1/runs", headers=auth(a, key=new_key()),
                              json={"url": url + "/", "client_id": a["client"]})
    assert r2.status_code == 202
    sites = world["client"].get("/v1/clients", headers=auth(a)).json()["items"][0]["sites"]
    assert [s["base_url"] for s in sites].count(url) == 1


@pytest.mark.parametrize("url,reason", [
    ("ftp://x.sa", "scheme_or_host"), ("http://localhost:3000", "not_public_host"),
    ("http://10.0.0.5/", "ip_address"), ("https://user:pw@shop.sa", "credentials_in_url"),
    ("https://intranet", "not_public_host"),
])
def test_invalid_url(world, url, reason):
    a = world["a"]
    body = assert_problem(world["client"].post("/v1/runs", headers=auth(a, key=new_key()),
                                               json={"url": url, "client_id": a["client"]}),
                          400, "invalid_url")
    assert body["detail"]["reason"] == reason


def test_run_already_active(world):
    a = world["a"]
    first = world["client"].post("/v1/runs", headers=auth(a, key=new_key()),
                                 json={"site_id": a["site"]}).json()
    body = assert_problem(world["client"].post("/v1/runs", headers=auth(a, key=new_key()),
                                               json={"site_id": a["site"]}),
                          409, "run_already_active")
    assert body["detail"]["run_id"] == first["run_id"]


def test_create_run_requires_idempotency_key(world):
    a = world["a"]
    body = assert_problem(world["client"].post("/v1/runs", headers=auth(a),
                                               json={"site_id": a["site"]}),
                          400, "invalid_request")
    assert body["detail"]["reason"] == "idempotency_key_required"


def test_replayed_post_returns_same_run_and_enqueues_once(world):
    a, q = world["a"], world["queue"]
    key = new_key()
    r1 = world["client"].post("/v1/runs", headers=auth(a, key=key), json={"site_id": a["site"]})
    jobs = len(q.jobs)
    r2 = world["client"].post("/v1/runs", headers=auth(a, key=key), json={"site_id": a["site"]})
    assert r2.status_code == 202 and r2.json() == r1.json()
    assert r2.headers["idempotent-replayed"] == "true"
    assert len(q.jobs) == jobs


def test_same_key_different_body_is_idempotency_conflict(world):
    a = world["a"]
    key = new_key()
    world["client"].post("/v1/runs", headers=auth(a, key=key), json={"site_id": a["site"]})
    assert_problem(world["client"].post("/v1/runs", headers=auth(a, key=key),
                                        json={"url": "https://other.sa", "client_id": a["client"]}),
                   409, "idempotency_conflict")


def test_idempotency_keys_are_per_tenant(world):
    a, b = world["a"], world["b"]
    key = new_key()
    ra = world["client"].post("/v1/runs", headers=auth(a, key=key), json={"site_id": a["site"]})
    rb = world["client"].post("/v1/runs", headers=auth(b, key=key), json={"site_id": b["site"]})
    assert ra.status_code == rb.status_code == 202
    assert ra.json()["run_id"] != rb.json()["run_id"]


def test_reviewer_user_id_must_be_a_reviewer(world):
    a = world["a"]
    assert_problem(world["client"].post("/v1/runs", headers=auth(a, key=new_key()),
                                        json={"site_id": a["site"], "reviewer_user_id": a["analyst"]}),
                   400, "approval_requires_reviewer")


def test_other_tenants_site_and_run_are_not_found(world):
    a, b = world["a"], world["b"]
    assert_problem(world["client"].post("/v1/runs", headers=auth(a, key=new_key()),
                                        json={"site_id": b["site"]}), 404, "not_found")
    rb = world["client"].post("/v1/runs", headers=auth(b, key=new_key()),
                              json={"site_id": b["site"]}).json()["run_id"]
    for path in (f"/v1/runs/{rb}", f"/v1/runs/{rb}/questions"):
        assert_problem(world["client"].get(path, headers=auth(a)), 404, "not_found")
    assert_problem(world["client"].post(f"/v1/runs/{rb}/cancel", headers=auth(a)), 404, "not_found")
    assert rb not in {x["id"] for x in world["client"].get("/v1/runs", headers=auth(a)).json()["items"]}


def test_list_runs_filters_and_paginates(world):
    a = world["a"]
    ids = []
    for _ in range(3):
        rid = world["client"].post("/v1/runs", headers=auth(a, key=new_key()),
                                   json={"site_id": a["site"]}).json()["run_id"]
        world["client"].post(f"/v1/runs/{rid}/cancel", headers=auth(a))
        ids.append(rid)
    p1 = world["client"].get("/v1/runs", params={"limit": 2, "status": "canceled",
                                                 "client_id": a["client"]}, headers=auth(a)).json()
    p2 = world["client"].get("/v1/runs", params={"limit": 2, "status": "canceled",
                                                 "cursor": p1["next_cursor"]}, headers=auth(a)).json()
    got = [x["id"] for x in p1["items"] + p2["items"]]
    assert got[:3] == list(reversed(ids)) and p2["next_cursor"] is None
    assert_problem(world["client"].get("/v1/runs", params={"cursor": "%%%"}, headers=auth(a)),
                   400, "invalid_request")


def test_cancel_then_cancel_again_is_illegal_transition(world):
    a = world["a"]
    rid = world["client"].post("/v1/runs", headers=auth(a, key=new_key()),
                               json={"site_id": a["site"]}).json()["run_id"]
    r = world["client"].post(f"/v1/runs/{rid}/cancel", headers=auth(a))
    assert r.status_code == 202 and r.json()["status"] == "canceled"
    body = assert_problem(world["client"].post(f"/v1/runs/{rid}/cancel", headers=auth(a)),
                          409, "illegal_transition")
    assert body["detail"] == {"from": "canceled", "to": "canceled"}


def test_resume_queued_run_reenqueues_start(world):
    a, q = world["a"], world["queue"]
    rid = world["client"].post("/v1/runs", headers=auth(a, key=new_key()),
                               json={"site_id": a["site"]}).json()["run_id"]
    r = world["client"].post(f"/v1/runs/{rid}/resume", headers=auth(a))
    assert r.json()["enqueued"] == "start" and q.jobs[-1][0] == "start_run"


def test_run_errors_surface_in_get_run(world):
    """site_unreachable / robots_disallow / stage_failed happen in the worker; the API
    reports them on the run, with the stage and message, never the trace."""
    a = world["a"]
    run = built_run(world, a, status="failed", kinds=())
    with psycopg.connect(world["admin"], autocommit=True) as c:
        c.execute("update runs set error_code='site_unreachable', error_detail=%s where id=%s",
                  (json.dumps({"stage": "crawl", "message": "timeout", "trace": "secret"}),
                   run["run"]))
        c.execute("update run_stages set status='failed', error_code='site_unreachable',"
                  " error_detail=%s where run_id=%s and key='crawl'",
                  (json.dumps({"message": "timeout", "trace": "secret"}), run["run"]))
    got = world["client"].get(f"/v1/runs/{run['run']}", headers=auth(a)).json()
    assert got["run"]["error"] == {"code": "site_unreachable", "stage": "crawl", "message": "timeout"}
    assert "secret" not in json.dumps(got)


def test_retry_failed_stage(world):
    a, q = world["a"], world["queue"]
    run = built_run(world, a, status="failed", kinds=())
    with psycopg.connect(world["admin"], autocommit=True) as c:
        c.execute("update run_stages set status='failed', error_code='stage_failed' where"
                  " run_id=%s and key='render'", (run["run"],))
    assert_problem(world["client"].post(f"/v1/runs/{run['run']}/stages/crawl/retry",
                                        headers=auth(a)), 409, "illegal_transition")
    assert_problem(world["client"].post(f"/v1/runs/{run['run']}/stages/nope/retry",
                                        headers=auth(a)), 404, "not_found")
    r = world["client"].post(f"/v1/runs/{run['run']}/stages/render/retry", headers=auth(a))
    assert r.status_code == 202, r.text
    assert q.jobs[-1][1] == (a["tenant"], run["run"], "render")
    got = world["client"].get(f"/v1/runs/{run['run']}", headers=auth(a)).json()
    assert got["run"]["status"] == "measuring"


# ============================================================ events (SSE)
def test_events_stream_reports_state_and_ends(world):
    a = world["a"]
    run = built_run(world, a)
    with world["client"].stream("GET", f"/v1/runs/{run['run']}/events",
                                params={"access_token": a["token"]}) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        text = "".join(r.iter_text())
    events = [blk.split("\n")[0].removeprefix("event: ") for blk in text.strip().split("\n\n")]
    assert events[0] == "run" and events[-1] == "end" and events.count("stage") == 6
    assert '"status": "ready_for_review"' in text


def test_events_query_token_only_works_for_events(world):
    a = world["a"]
    assert_problem(world["client"].get("/v1/me", params={"access_token": a["token"]}),
                   401, "unauthorized")


# ============================================================ answers
def test_questions_and_answers_flow(world):
    a = world["a"]
    run = built_run(world, a, status="awaiting_evidence", kinds=())
    base = f"/v1/runs/{run['run']}"
    qs = world["client"].get(f"{base}/questions", headers=auth(a)).json()
    assert qs["expected"] == 4 and qs["captured"] == 0
    assert qs["items"][0]["answers"] == {"chatgpt": None, "gemini": None}

    r = world["client"].post(f"{base}/answers", headers=auth(a, key=new_key()), json={
        "question_id": "q1", "engine": "chatgpt",
        "answer_text": "أنصح بـ متجر تمر، وموقعهم https://tamr.test/products/x"})
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["scoring"]["brand_mentioned"] is True and s["scoring"]["brand_cited_domain"] is True
    assert s["captured"] == 1 and s["expected"] == 4 and s["rebuild_needed"] is False

    # A corrected paste replaces the earlier one in the counts (D-059).
    world["client"].post(f"{base}/answers", headers=auth(a, key=new_key()), json={
        "question_id": "q1", "engine": "chatgpt", "answer_text": "ما أعرف متجر محدد"})
    qs = world["client"].get(f"{base}/questions", headers=auth(a)).json()
    assert qs["captured"] == 1
    assert qs["items"][0]["answers"]["chatgpt"]["brand_mentioned"] is False

    resc = world["client"].post(f"{base}/answers/{s['answer_id']}/rescore", headers=auth(a))
    assert resc.status_code == 200 and resc.json()["scoring"]["brand_mentioned"] is True


@pytest.mark.parametrize("payload,status,code", [
    ({"question_id": "q1", "engine": "chatgpt", "answer_text": "   "}, 400, "invalid_request"),
    ({"question_id": "q9", "engine": "chatgpt", "answer_text": "x"}, 404, "not_found"),
    ({"question_id": "q1", "engine": "perplexity", "answer_text": "x"}, 400, "invalid_request"),
    ({"question_id": "q1", "engine": "chatgpt", "answer_text": "x", "capture_method": "api"},
     400, "invalid_request"),
    ({"question_id": "q1", "engine": "chatgpt", "answer_text": "x",
      "captured_at": "2099-01-01T00:00:00Z"}, 400, "invalid_request"),
])
def test_answer_validation(world, payload, status, code):
    a = world["a"]
    run = built_run(world, a, status="awaiting_evidence", kinds=())
    assert_problem(world["client"].post(f"/v1/runs/{run['run']}/answers",
                                        headers=auth(a, key=new_key()), json=payload), status, code)


def test_answers_closed_while_measuring(world):
    a = world["a"]
    run = built_run(world, a, status="measuring", kinds=())
    assert_problem(world["client"].post(f"/v1/runs/{run['run']}/answers",
                                        headers=auth(a, key=new_key()),
                                        json={"question_id": "q1", "engine": "chatgpt",
                                              "answer_text": "x"}), 409, "answers_closed")


# ============================================================ build
def test_build_moves_to_generating_and_enqueues(world):
    a, q = world["a"], world["queue"]
    run = built_run(world, a, status="awaiting_evidence", kinds=())
    r = world["client"].post(f"/v1/runs/{run['run']}/build", headers=auth(a, key=new_key()),
                             json={"kinds": ["technical_audit"]})
    assert r.status_code == 202 and r.json()["kinds"] == ["technical_audit"]
    assert q.jobs[-1][1] == (a["tenant"], run["run"], "aivis_score")
    with psycopg.connect(world["admin"]) as c:
        req = c.execute("select metrics from run_stages where run_id=%s and key='build'",
                        (run["run"],)).fetchone()[0]
    assert req == {"requested_kinds": ["technical_audit"]}
    assert_problem(world["client"].post(f"/v1/runs/{run['run']}/build",
                                        headers=auth(a, key=new_key()), json={}),
                   409, "illegal_transition")


def test_build_rejects_unknown_kinds(world):
    a = world["a"]
    run = built_run(world, a, status="awaiting_evidence", kinds=())
    assert_problem(world["client"].post(f"/v1/runs/{run['run']}/build",
                                        headers=auth(a, key=new_key()),
                                        json={"kinds": ["client_summary"]}),
                   400, "invalid_request")


# ============================================================ artefacts
def test_versions_body_numbers(world):
    a = world["a"]
    run = built_run(world, a)
    art = run["artefacts"]["technical_audit"]
    vs = world["client"].get(f"/v1/artefacts/{art['id']}/versions", headers=auth(a)).json()
    assert vs["items"][0]["status"] == "pending_review" and vs["items"][0]["approvals"] == []
    body = world["client"].get(f"/v1/artefacts/{art['id']}/versions/1/body", headers=auth(a))
    assert body.status_code == 200 and "report" in body.text
    assert body.headers["x-approval-status"] == "pending_review"
    assert "default-src 'none'" in body.headers["content-security-policy"]
    nums = world["client"].get(f"/v1/artefacts/{art['id']}/versions/1/numbers",
                               headers=auth(a)).json()["items"]
    assert nums[0]["key"] == "pages_crawled" and nums[0]["value_num"] == 45
    assert nums[0]["source_table"] == "pages" and nums[0]["method"] == "sql_aggregate"


def test_artefact_errors(world):
    a, b = world["a"], world["b"]
    run = built_run(world, a)
    art = run["artefacts"]["technical_audit"]["id"]
    assert_problem(world["client"].get(f"/v1/artefacts/{art}/versions/2/body", headers=auth(a)),
                   404, "not_found")
    assert_problem(world["client"].get(f"/v1/artefacts/{art}/versions/1/body",
                                       params={"format": "md"}, headers=auth(a)), 404, "not_found")
    assert_problem(world["client"].get(f"/v1/artefacts/{art}/versions", headers=auth(b)),
                   404, "not_found")
    failed = built_run(world, a, build_ok=False)["artefacts"]["technical_audit"]["id"]
    assert_problem(world["client"].get(f"/v1/artefacts/{failed}/versions/1/body", headers=auth(a)),
                   409, "artefact_not_ready")
    gone = built_run(world, a)
    world["storage"].s3.delete_object(Bucket="api-test",
                                      Key=gone["artefacts"]["technical_audit"]["ref"])
    assert_problem(world["client"].get(
        f"/v1/artefacts/{gone['artefacts']['technical_audit']['id']}/versions/1/body",
        headers=auth(a)), 422, "evidence_missing")


# ============================================================ approvals
def approve(world, t, version_id, name="سارة المراجِعة", decision="approve", analyst=False):
    return world["client"].post("/v1/approvals", headers=auth(t, analyst=analyst, key=new_key()),
                                json={"artefact_version_id": version_id, "decision": decision,
                                      "reviewer_name": name})


def test_approval_records_named_reviewer_and_timestamp(world):
    a = world["a"]
    vid = built_run(world, a)["artefacts"]["technical_audit"]["version_id"]
    r = approve(world, a, vid)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "approved" and body["reviewer_user_id"] == a["reviewer"]
    assert body["reviewer_name"] == "سارة المراجِعة" and body["decided_at"]
    assert body["applied"] is False


def test_approval_without_typed_name_or_by_non_reviewer(world):
    a = world["a"]
    vid = built_run(world, a)["artefacts"]["technical_audit"]["version_id"]
    assert_problem(approve(world, a, vid, name="  "), 400, "approval_requires_reviewer")
    assert_problem(approve(world, a, vid, analyst=True), 400, "approval_requires_reviewer")


def test_approval_reviewer_comes_from_token_not_body(world):
    a = world["a"]
    vid = built_run(world, a)["artefacts"]["technical_audit"]["version_id"]
    r = world["client"].post("/v1/approvals", headers=auth(a, analyst=True, key=new_key()),
                             json={"artefact_version_id": vid, "decision": "approve",
                                   "reviewer_name": "سارة", "reviewer_user_id": a["reviewer"]})
    assert_problem(r, 400, "approval_requires_reviewer")


def test_approval_on_failed_build_or_old_version_is_not_ready(world):
    a = world["a"]
    failed = built_run(world, a, build_ok=False)["artefacts"]["technical_audit"]["version_id"]
    assert_problem(approve(world, a, failed), 409, "artefact_not_ready")
    run = built_run(world, a)
    art = run["artefacts"]["technical_audit"]
    with psycopg.connect(world["admin"], autocommit=True) as c:
        c.execute("insert into artefact_versions (tenant_id, artefact_id, version, render_format,"
                  " body_ref, produced_by, build_ok) values (%s,%s,2,'html',%s,'report_builder',"
                  "true)", (a["tenant"], art["id"], art["ref"]))
    body = assert_problem(approve(world, a, art["version_id"]), 409, "artefact_not_ready")
    assert body["detail"]["reason"] == "superseded_by_newer_version"


def test_approval_of_other_tenants_version_is_not_found(world):
    a, b = world["a"], world["b"]
    vid = built_run(world, b)["artefacts"]["technical_audit"]["version_id"]
    assert_problem(approve(world, a, vid), 404, "not_found")


def test_bad_decision_is_invalid_request(world):
    a = world["a"]
    vid = built_run(world, a)["artefacts"]["technical_audit"]["version_id"]
    assert_problem(approve(world, a, vid, decision="yes"), 400, "invalid_request")


# ============================================================ delivery
def test_deliver_requires_every_artefact_approved(world):
    a = world["a"]
    run = built_run(world, a, kinds=("technical_audit", "ai_visibility"))
    approve(world, a, run["artefacts"]["technical_audit"]["version_id"])
    body = assert_problem(world["client"].post(f"/v1/runs/{run['run']}/deliver",
                                               headers=auth(a, key=new_key()),
                                               json={"channel": "link"}),
                          409, "artefact_not_ready")
    assert [x["kind"] for x in body["detail"]["artefacts"]] == ["ai_visibility"]
    assert world["client"].get(f"/v1/runs/{run['run']}",
                               headers=auth(a)).json()["actions"]["can_deliver"] is False

    approve(world, a, run["artefacts"]["ai_visibility"]["version_id"])
    assert world["client"].get(f"/v1/runs/{run['run']}",
                               headers=auth(a)).json()["actions"]["can_deliver"] is True
    r = world["client"].post(f"/v1/runs/{run['run']}/deliver", headers=auth(a, key=new_key()),
                             json={"channel": "link"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "delivered" and len(d["links"]) == 2
    assert all(l["expires_in_s"] == 300 and l["url"].startswith("https://") for l in d["links"])


def test_deliver_email_is_v2(world):
    a = world["a"]
    run = built_run(world, a)
    assert_problem(world["client"].post(f"/v1/runs/{run['run']}/deliver",
                                        headers=auth(a, key=new_key()),
                                        json={"channel": "email", "to": "x@y.z"}),
                   400, "invalid_request")


def test_a_new_version_resets_status_to_pending_review(world):
    a = world["a"]
    run = built_run(world, a)
    art = run["artefacts"]["technical_audit"]
    approve(world, a, art["version_id"])
    with psycopg.connect(world["admin"], autocommit=True) as c:
        c.execute("insert into artefact_versions (tenant_id, artefact_id, version, render_format,"
                  " body_ref, produced_by, build_ok) values (%s,%s,2,'html',%s,'report_builder',"
                  "true)", (a["tenant"], art["id"], art["ref"]))
    got = world["client"].get(f"/v1/runs/{run['run']}", headers=auth(a)).json()
    latest = got["artefacts"][0]["latest_version"]
    assert latest["version"] == 2 and latest["status"] == "pending_review"
    assert got["actions"]["can_deliver"] is False


# ============================================================ Phase 4: cost & model outputs
def test_cost_estimate_before_build(world):
    a = world["a"]
    run = built_run(world, a, status="awaiting_evidence", kinds=())
    c = world["client"]
    full = c.get(f"/v1/runs/{run['run']}/cost-estimate", headers=auth(a)).json()
    assert [s["step"] for s in full["steps"]] == ["analysis", "extract_facts", "brief"]
    assert full["spent_usd"] == "0" and full["budget_usd"] == "0.6000" and full["within_budget"]
    only = c.get(f"/v1/runs/{run['run']}/cost-estimate?kinds=technical_audit", headers=auth(a))
    assert [s["step"] for s in only.json()["steps"]] == ["analysis"]
    detail = c.get(f"/v1/runs/{run['run']}", headers=auth(a)).json()
    assert detail["cost_estimate"]["ceiling_usd"] == full["ceiling_usd"]
    assert_problem(c.get(f"/v1/runs/{run['run']}/cost-estimate?kinds=nope", headers=auth(a)),
                   400, "invalid_request")


def test_build_refused_when_the_ceiling_passes_the_budget(world):
    a = world["a"]
    run = built_run(world, a, status="awaiting_evidence", kinds=())
    with psycopg.connect(world["admin"], autocommit=True) as x:
        x.execute("update runs set cost_budget_usd = 0.05 where id = %s", (run["run"],))
    before = len(world["queue"].jobs)
    r = world["client"].post(f"/v1/runs/{run['run']}/build", headers=auth(a, key=new_key()),
                             json={"kinds": ["technical_audit"]})
    assert_problem(r, 429, "budget_exceeded")
    assert r.json()["detail"]["budget_usd"] == "0.0500"
    assert len(world["queue"].jobs) == before
    ok = world["client"].post(f"/v1/runs/{run['run']}/build", headers=auth(a, key=new_key()),
                              json={"kinds": ["ai_visibility"]})           # no model step
    assert ok.status_code == 202


def _brief_pv(world):
    with psycopg.connect(world["admin"]) as x:
        return str(x.execute("select v.id from prompt_versions v join prompts p on"
                             " p.id = v.prompt_id where p.key = 'brief' and p.tenant_id is null"
                             " and v.status = 'active'").fetchone()[0])


def test_reviewer_edit_becomes_a_new_pending_version_with_provenance(world):
    a = world["a"]
    run = built_run(world, a, kinds=())
    pv = _brief_pv(world)
    text = "## الصفحة المقترحة\nدليل شراء.\n- من {{num:rule_title_max}} حرفًا كحد أعلى للعنوان"
    r = world["client"].post(f"/v1/runs/{run['run']}/model-outputs",
                             headers=auth(a, key=new_key()),
                             json={"kind": "content_brief", "text": text, "prompt_version_id": pv})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["version"] == 1 and out["status"] == "pending_review"
    assert out["number_keys"] == ["rule_title_max"]
    with psycopg.connect(world["admin"]) as x:
        pb, pvid, ok = x.execute("select produced_by, prompt_version_id, build_ok from"
                                 " artefact_versions where id = %s",
                                 (out["artefact_version_id"],)).fetchone()
        src = x.execute("select source_table, method from numbers where artefact_version_id = %s"
                        " and key = 'rule_title_max'", (out["artefact_version_id"],)).fetchone()
    assert pb == f"human:{a['reviewer']}" and str(pvid) == pv and ok
    assert src[0] == "runs" and src[1].startswith("rule_config")
    body = world["client"].get(f"/v1/artefacts/{out['artefact_id']}/versions/1/body",
                               headers=auth(a))
    assert 'data-key="rule_title_max"' in body.text and "دليل شراء" in body.text


@pytest.mark.parametrize("text,status,code", [
    ("الصفحة تزيد المبيعات 30%", 422, "unbound_placeholder"),        # bare number
    ("{{num:made_up_key}} صفحة", 422, "unbound_placeholder"),          # no such fact
])
def test_reviewer_edit_with_unbacked_numbers_is_rejected_without_a_version(world, text, status, code):
    a = world["a"]
    run = built_run(world, a, kinds=())
    r = world["client"].post(f"/v1/runs/{run['run']}/model-outputs",
                             headers=auth(a, key=new_key()),
                             json={"kind": "content_brief", "text": text,
                                   "prompt_version_id": _brief_pv(world)})
    assert_problem(r, status, code)
    with psycopg.connect(world["admin"]) as x:
        assert x.execute("select count(*) from artefacts where run_id = %s",
                         (run["run"],)).fetchone()[0] == 0


def test_model_outputs_only_during_review_and_only_for_brief_prompts(world):
    a = world["a"]
    measuring = built_run(world, a, status="awaiting_evidence", kinds=())
    body = {"kind": "content_brief", "text": "نص", "prompt_version_id": _brief_pv(world)}
    assert_problem(world["client"].post(f"/v1/runs/{measuring['run']}/model-outputs",
                                        headers=auth(a, key=new_key()), json=body),
                   409, "illegal_transition")
    review = built_run(world, a, kinds=())
    assert_problem(world["client"].post(f"/v1/runs/{review['run']}/model-outputs",
                                        headers=auth(a, key=new_key()),
                                        json={**body, "kind": "drafted_section"}),
                   400, "invalid_request")
    with psycopg.connect(world["admin"]) as x:
        other = str(x.execute("select v.id from prompt_versions v join prompts p on"
                              " p.id = v.prompt_id where p.key = 'analysis'").fetchone()[0])
    assert_problem(world["client"].post(f"/v1/runs/{review['run']}/model-outputs",
                                        headers=auth(a, key=new_key()),
                                        json={**body, "prompt_version_id": other}),
                   400, "invalid_request")
