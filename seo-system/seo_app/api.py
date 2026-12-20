"""HTTP API v1 (blueprint section 3).

* JSON in and out; errors are RFC 7807 problems with the system's codes (seo_app.errors).
* Every request is authenticated by TenantMiddleware; every database transaction
  sets app.tenant_id, so RLS decides what exists. A row of another tenant is
  simply "not found".
* POSTs that create something require an Idempotency-Key (seo_app.idempotency).
* No pipeline work happens inside a request (blueprint 3.5): handlers change state
  in one transaction and enqueue the worker job only after it commits.
* Run status changes go through seo_core.run_state.transition; an illegal one is
  409 illegal_transition.

Endpoints beyond the blueprint's table, needed by the v1 screens:
GET /v1/me, GET /v1/clients (screen 2), POST /v1/runs/{id}/stages/{key}/retry
(screen 5, D-021) and POST /v1/runs/{id}/resume (D-052).
POST /v1/runs/{id}/model-outputs belongs to the model gateway (Phase 4).
"""
from __future__ import annotations

import base64
import ipaddress
import json
import logging
import os
import pathlib
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterator, Literal
from urllib.parse import urlparse, urlunparse

import psycopg
from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse, PlainTextResponse,
                               RedirectResponse, StreamingResponse)
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from seo_app import errors, idempotency
from seo_app.approvals import DECISIONS, ApprovalError, record_approval, version_status
from seo_app.auth import TenantMiddleware
from seo_app.db import tenant_transaction
from seo_app.errors import ApiError
from seo_core.aivis import score_answer
from seo_core.model_text import MACROS, placeholder_blocks
from seo_core.report import BuildError, build_report
from seo_gateway.gateway import estimate as cost_estimate
from seo_core.run_state import ACTIVE, TERMINAL, IllegalTransition, transition
from seo_worker import numbers_catalog as nc
from seo_worker.numbers_catalog import LATEST_ANSWERS
from seo_worker.stages import TEMPLATES, Ctx, _model_facts, build_artefact, load_run
from seo_worker.runner import (ALL_STAGES, BUILD_KINDS, build_job, create_run, prepare_build,
                               prepare_retry, retry_job)

log = logging.getLogger("seo_app")

LINK_TTL_S = 300                       # delivery links live 5 minutes (blueprint 6, D-022)
EVENTS_POLL_S = 1.0
EVENTS_HEARTBEAT_S = 15.0
STAGE_ORDER = ALL_STAGES


# ====================================================================== settings
@dataclass(frozen=True)
class ApiSettings:
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL"))
    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET"))
    redis_url: str = field(default_factory=lambda: os.environ.get("REDIS_URL",
                                                                  "redis://localhost:6379/0"))
    s3_endpoint: str = field(default_factory=lambda: _env("S3_ENDPOINT"))
    s3_bucket: str = field(default_factory=lambda: os.environ.get("S3_BUCKET", "seo-evidence"))
    s3_access_key: str = field(default_factory=lambda: _env("S3_ACCESS_KEY"))
    s3_secret_key: str = field(default_factory=lambda: _env("S3_SECRET_KEY"))
    events_max_s: float = field(default_factory=lambda: float(
        os.environ.get("EVENTS_MAX_S", "1800")))


def _env(name: str) -> str:
    v = os.environ.get(name)
    if not v:
        raise RuntimeError(f"{name} is not set (see .env.example)")
    return v


# ====================================================================== bodies
class RunCreate(BaseModel):
    site_id: str | None = None
    url: str | None = Field(default=None, max_length=2048)
    client_id: str | None = None
    question_set_id: str | None = None
    reviewer_user_id: str | None = None


class AnswerCreate(BaseModel):
    question_id: str = Field(min_length=1, max_length=64)
    engine: str = Field(min_length=1, max_length=40)
    answer_text: str = Field(max_length=20000)
    capture_method: Literal["human_paste"] = "human_paste"   # engine APIs are out of v1 scope
    captured_at: datetime | None = None


class BuildRequest(BaseModel):
    kinds: list[str] | None = None


class ModelOutputCreate(BaseModel):
    kind: Literal["content_brief"]                 # drafted_section is v2
    text: str = Field(min_length=1, max_length=20000)
    prompt_version_id: str


class ApprovalCreate(BaseModel):
    artefact_version_id: str
    decision: str
    reviewer_name: str = ""          # empty -> approval_requires_reviewer, not a schema error
    note: str | None = Field(default=None, max_length=4000)


class DeliverRequest(BaseModel):
    channel: str = "link"
    to: str | None = None


# ====================================================================== helpers
def _uuid(value: str | None, field_name: str) -> str:
    import uuid
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError):
        raise ApiError("not_found", {"field": field_name}) from None


def _iso(v):
    return v.isoformat() if isinstance(v, datetime) else v


def _num(v):
    return float(v) if v is not None else None


def normalize_site_url(raw: str) -> str:
    """Validate a site URL a user typed (screen 4). Public http(s) hosts only."""
    raw = (raw or "").strip()
    if raw and "://" not in raw:
        raw = "https://" + raw
    p = urlparse(raw)
    host = (p.hostname or "").lower()
    bad = {"reason": None, "url": raw}
    if p.scheme not in ("http", "https") or not host:
        bad["reason"] = "scheme_or_host"
    elif host == "localhost" or host.endswith((".local", ".internal", ".localhost")) or "." not in host:
        bad["reason"] = "not_public_host"
    else:
        try:
            ipaddress.ip_address(host.strip("[]"))
            bad["reason"] = "ip_address"            # crawl sites by name, never by raw IP
        except ValueError:
            pass
    if p.username or p.password:
        bad["reason"] = "credentials_in_url"
    if bad["reason"]:
        raise ApiError("invalid_url", bad)
    netloc = host + (f":{p.port}" if p.port and p.port not in (80, 443) else "")
    path = p.path or "/"
    return urlunparse((p.scheme, netloc, path, "", "", ""))


def _cursor_encode(created_at: datetime, rid) -> str:
    return base64.urlsafe_b64encode(f"{created_at.isoformat()}|{rid}".encode()).decode()


def _cursor_decode(cursor: str) -> tuple[datetime, str]:
    try:
        ts, rid = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
        return datetime.fromisoformat(ts), _uuid(rid, "cursor")
    except (ValueError, UnicodeDecodeError, ApiError):
        raise ApiError("invalid_request", {"field": "cursor", "reason": "malformed"}) from None


# ====================================================================== app
def create_app(settings: ApiSettings | None = None, *, queue=None, storage=None,
               pool: ConnectionPool | None = None) -> FastAPI:
    settings = settings or ApiSettings()
    if queue is None:
        from seo_worker.queue import ArqClientQueue
        queue = ArqClientQueue(settings.redis_url)
    if storage is None:
        from seo_worker.storage import Storage
        storage = Storage(settings.s3_endpoint, settings.s3_bucket, settings.s3_access_key,
                          settings.s3_secret_key)
    pool = pool or ConnectionPool(settings.database_url, min_size=1, max_size=10, open=True,
                                  kwargs={"autocommit": False})

    app = FastAPI(title="SEO Pilot API", version="1.0.0")
    app.add_middleware(TenantMiddleware, secret=settings.jwt_secret)
    errors.install(app)
    app.state.pool, app.state.queue, app.state.storage = pool, queue, storage

    # ---------------------------------------------------------------- db
    @contextmanager
    def tx(request: Request) -> Iterator[psycopg.Connection]:
        """One tenant-scoped transaction (D-013): app.tenant_id lives and dies with it."""
        with pool.connection() as conn:
            with tenant_transaction(conn, tenant_id=request.state.tenant_id,
                                    user_id=request.state.user_id, actor_type="user"):
                yield conn

    def current_user(request: Request) -> dict:
        with tx(request) as c:
            row = c.execute("select id, email::text, name_ar, is_reviewer from users where id = %s"
                            " and deleted_at is null", (request.state.user_id,)).fetchone()
        if row is None:          # token for a user that no longer exists in this tenant
            raise ApiError("unauthorized", {"reason": "unknown_user"})
        return {"id": str(row[0]), "email": row[1], "name_ar": row[2], "is_reviewer": row[3]}

    def enqueue_after_commit(fn: str, *args, job_id: str) -> bool:
        try:
            queue.enqueue(fn, *args, job_id=job_id)
            return True
        except Exception:                      # noqa: BLE001 - the state change already committed
            log.exception("enqueue failed for %s %s; POST /v1/runs/{id}/resume recovers", fn, args)
            return False

    # ---------------------------------------------------------------- reads
    def run_row(c, run_id: str) -> dict:
        cur = c.execute(
            "select r.id, r.site_id, s.client_id, cl.name_ar as client_name, s.base_url,"
            " s.platform, r.status, r.error_code, r.error_detail, r.question_set_id,"
            " r.cost_budget_usd, r.created_at, r.started_at, r.finished_at, r.requested_by,"
            " (select coalesce(sum(cost_usd), 0) from model_calls m where m.run_id = r.id)"
            " as cost_usd"
            " from runs r join sites s on s.id = r.site_id join clients cl on cl.id = s.client_id"
            " where r.id = %s and r.deleted_at is null", (_uuid(run_id, "run_id"),))
        row = cur.fetchone()
        if row is None:
            raise ApiError("not_found", {"resource": "run", "id": run_id})
        return dict(zip([d.name for d in cur.description], row))

    def run_summary(r: dict) -> dict:
        detail = r["error_detail"] or {}
        return {
            "id": str(r["id"]), "status": r["status"], "site_id": str(r["site_id"]),
            "client_id": str(r["client_id"]), "client_name": r["client_name"],
            "base_url": r["base_url"], "platform": r["platform"],
            "error": ({"code": r["error_code"], "stage": detail.get("stage"),
                       "message": detail.get("message")} if r["error_code"] else None),
            "cost_usd": _num(r["cost_usd"]), "cost_budget_usd": _num(r["cost_budget_usd"]),
            "created_at": _iso(r["created_at"]), "started_at": _iso(r["started_at"]),
            "finished_at": _iso(r["finished_at"]),
        }

    def stages_of(c, run_id) -> list[dict]:
        out = []
        for key, status, attempt, started, finished, metrics, code, detail in c.execute(
                "select key, status, attempt, started_at, finished_at, metrics, error_code,"
                " error_detail from run_stages where run_id = %s", (run_id,)).fetchall():
            detail = detail or {}
            out.append({"key": key, "status": status, "attempt": attempt,
                        "started_at": _iso(started), "finished_at": _iso(finished),
                        "metrics": metrics or {},
                        "error": ({"code": code, "message": detail.get("message"),
                                   "retry_in_s": detail.get("retry_in_s")} if code else None)})
        return sorted(out, key=lambda s: STAGE_ORDER.index(s["key"]))

    def artefacts_of(c, run_id) -> list[dict]:
        out = []
        for aid, kind, vid, ver, ok, err, created in c.execute(
                "select a.id, a.kind, v.id, v.version, v.build_ok, v.build_error, v.created_at"
                " from artefacts a left join lateral (select * from artefact_versions v where"
                " v.artefact_id = a.id order by version desc limit 1) v on true"
                " where a.run_id = %s and a.deleted_at is null order by a.kind", (run_id,)):
            latest = None
            if vid:
                latest = {"id": str(vid), "version": ver, "build_ok": ok, "build_error": err,
                          "status": version_status(c, vid), "created_at": _iso(created)}
            out.append({"id": str(aid), "kind": kind, "latest_version": latest})
        return out

    def evidence_of(c, run: dict) -> dict:
        if not run["question_set_id"]:
            return {"questions": 0, "engines": [], "expected": 0, "captured": 0}
        q, engines = c.execute("select questions, engines from question_sets where id = %s",
                               (run["question_set_id"],)).fetchone()
        captured = c.execute(f"select count(*) from ({LATEST_ANSWERS}) a",
                             {"run": run["id"]}).fetchone()[0]
        return {"questions": len(q), "engines": list(engines), "expected": len(q) * len(engines),
                "captured": captured}

    # ---------------------------------------------------------------- UI (Phase 5)
    web = pathlib.Path(__file__).resolve().parents[1] / "web"
    ui_csp = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';"
              " img-src 'self' data:; frame-src 'self' about:; connect-src 'self';"
              " object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")

    @app.get("/app", include_in_schema=False)
    def ui_index():
        return FileResponse(web / "index.html", headers={
            "Content-Security-Policy": ui_csp, "Cache-Control": "no-cache",
            "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"})

    @app.get("/app/assets/{name}", include_in_schema=False)
    def ui_asset(name: str):
        if name not in ("app.js", "styles.css"):
            raise ApiError("not_found", {"resource": "asset", "name": name})
        return FileResponse(web / name, headers={
            "Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": ui_csp},
            media_type="text/javascript" if name.endswith(".js") else "text/css")

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/app")

    # ---------------------------------------------------------------- misc
    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/v1/me")
    def me(request: Request, user: dict = Depends(current_user)):
        return {**user, "tenant_id": request.state.tenant_id}

    @app.get("/v1/clients")
    def clients(request: Request, _u: dict = Depends(current_user)):
        """Screen 2: each client with its sites and latest run."""
        with tx(request) as c:
            items = []
            for cid, name, domain, created in c.execute(
                    "select id, name_ar, brand_domain, created_at from clients"
                    " where deleted_at is null order by created_at").fetchall():
                sites = [{"id": str(s), "base_url": u, "platform": p} for s, u, p in c.execute(
                    "select id, base_url, platform from sites where client_id = %s and"
                    " deleted_at is null order by created_at", (cid,))]
                last = c.execute(
                    "select r.id, r.status, r.created_at from runs r join sites s on s.id ="
                    " r.site_id where s.client_id = %s and r.deleted_at is null"
                    " order by r.created_at desc limit 1", (cid,)).fetchone()
                items.append({"id": str(cid), "name_ar": name, "brand_domain": domain,
                              "created_at": _iso(created), "sites": sites,
                              "last_run": ({"id": str(last[0]), "status": last[1],
                                            "created_at": _iso(last[2])} if last else None)})
        return {"items": items}

    # ---------------------------------------------------------------- runs
    @app.post("/v1/runs", status_code=202)
    def create_run_ep(body: RunCreate, request: Request, user: dict = Depends(current_user)):
        key = idempotency.require_key(request)
        payload = body.model_dump()
        with tx(request) as c:
            replay = idempotency.begin(c, request, key, payload)
            if replay:
                return replay
            site_id, client_id = _resolve_site(c, request, body)
            qs_id = _resolve_question_set(c, client_id, body.question_set_id)
            reviewer = _resolve_reviewer(c, body.reviewer_user_id)
            active = c.execute("select id from runs where site_id = %s and status = any(%s) and"
                               " deleted_at is null", (site_id, list(ACTIVE))).fetchone()
            if active:
                raise ApiError("run_already_active", {"run_id": str(active[0])})
            try:
                with c.transaction():
                    rid = create_run(c, tenant_id=request.state.tenant_id, site_id=site_id,
                                     requested_by=user["id"], question_set_id=qs_id,
                                     idempotency_key=key, commit=False)
            except psycopg.errors.UniqueViolation:          # lost a race with another request
                active = c.execute("select id from runs where site_id = %s and status = any(%s)",
                                   (site_id, list(ACTIVE))).fetchone()
                raise ApiError("run_already_active",
                               {"run_id": str(active[0]) if active else None}) from None
            c.execute("insert into audit_events (tenant_id, actor_user_id, actor_type, entity,"
                      " entity_id, action, detail) values (%s,%s,'user','runs',%s,'run.created',%s)",
                      (request.state.tenant_id, user["id"], rid,
                       Jsonb({"site_id": site_id, "question_set_id": qs_id,
                              "reviewer_user_id": reviewer})))
            resp = {"run_id": rid, "status": "queued", "poll_url": f"/v1/runs/{rid}",
                    "events_url": f"/v1/runs/{rid}/events"}
            idempotency.finish(c, request, key, 202, resp, rid)
        enqueue_after_commit("start_run", request.state.tenant_id, rid, job_id=f"{rid}:start")
        return JSONResponse(resp, status_code=202)

    def _resolve_site(c, request, body: RunCreate) -> tuple[str, str]:
        if body.site_id:
            row = c.execute("select id, client_id from sites where id = %s and deleted_at is null",
                            (_uuid(body.site_id, "site_id"),)).fetchone()
            if not row:
                raise ApiError("not_found", {"resource": "site", "id": body.site_id})
            return str(row[0]), str(row[1])
        if not (body.url and body.client_id):
            raise ApiError("invalid_request", {"reason": "site_id_or_url_and_client_id_required"})
        url = normalize_site_url(body.url)
        client = c.execute("select id from clients where id = %s and deleted_at is null",
                           (_uuid(body.client_id, "client_id"),)).fetchone()
        if not client:
            raise ApiError("not_found", {"resource": "client", "id": body.client_id})
        alt = url[:-1] if url.endswith("/") else url + "/"
        row = c.execute("select id from sites where client_id = %s and base_url = any(%s) and"
                        " deleted_at is null", (client[0], [url, alt])).fetchone()
        if row:
            return str(row[0]), str(client[0])
        sid = c.execute("insert into sites (tenant_id, client_id, base_url) values (%s,%s,%s)"
                        " returning id", (request.state.tenant_id, client[0], url)).fetchone()[0]
        return str(sid), str(client[0])

    def _resolve_question_set(c, client_id: str, qs_id: str | None) -> str | None:
        if qs_id:
            row = c.execute("select id from question_sets where id = %s and client_id = %s",
                            (_uuid(qs_id, "question_set_id"), client_id)).fetchone()
            if not row:
                raise ApiError("not_found", {"resource": "question_set", "id": qs_id})
            return str(row[0])
        row = c.execute("select id from question_sets where client_id = %s"
                        " order by created_at desc limit 1", (client_id,)).fetchone()
        return str(row[0]) if row else None

    def _resolve_reviewer(c, reviewer_user_id: str | None) -> str | None:
        if not reviewer_user_id:
            return None
        row = c.execute("select id from users where id = %s and is_reviewer and deleted_at is null",
                        (_uuid(reviewer_user_id, "reviewer_user_id"),)).fetchone()
        if not row:
            raise ApiError("approval_requires_reviewer",
                           {"reason": "reviewer_user_id is not a reviewer in this tenant"})
        return str(row[0])

    def default_kinds(r) -> list[str]:
        return [k for k in BUILD_KINDS if r["question_set_id"] or k == "technical_audit"]

    @app.get("/v1/runs/{run_id}/cost-estimate")
    def get_cost_estimate(run_id: str, request: Request, kinds: str | None = None,
                          _u: dict = Depends(current_user)):
        """D-032: what Build would cost at most, before the user presses it (screen 5)."""
        wanted = [k for k in (kinds or "").split(",") if k] or None
        if wanted and set(wanted) - set(BUILD_KINDS):
            raise ApiError("invalid_request", {"field": "kinds", "allowed": list(BUILD_KINDS)})
        with tx(request) as c:
            r = run_row(c, run_id)
            return cost_estimate(c, r["id"], wanted or default_kinds(r))

    @app.get("/v1/runs/{run_id}")
    def get_run(run_id: str, request: Request, _u: dict = Depends(current_user)):
        with tx(request) as c:
            r = run_row(c, run_id)
            evidence = evidence_of(c, r)
            artefacts = artefacts_of(c, r["id"])
            return {
                "run": run_summary(r), "stages": stages_of(c, r["id"]), "artefacts": artefacts,
                "cost_usd": _num(r["cost_usd"]), "evidence": evidence,
                "cost_estimate": cost_estimate(c, r["id"], default_kinds(r)),
                "actions": {
                    "can_cancel": r["status"] in ACTIVE,
                    "can_answer": r["status"] in ("awaiting_evidence", "ready_for_review")
                    and bool(r["question_set_id"]),
                    "can_build": r["status"] in ("awaiting_evidence", "ready_for_review"),
                    "can_deliver": r["status"] == "ready_for_review" and bool(artefacts) and all(
                        a["latest_version"] and a["latest_version"]["status"] == "approved"
                        for a in artefacts),
                },
            }

    @app.get("/v1/runs")
    def list_runs(request: Request, client_id: str | None = None, status: str | None = None,
                  cursor: str | None = None, limit: int = Query(20, ge=1, le=100),
                  _u: dict = Depends(current_user)):
        where, args = ["r.deleted_at is null"], []
        if client_id:
            where.append("s.client_id = %s")
            args.append(_uuid(client_id, "client_id"))
        if status:
            where.append("r.status = %s")
            args.append(status)
        if cursor:
            ts, rid = _cursor_decode(cursor)
            where.append("(r.created_at, r.id) < (%s, %s)")
            args += [ts, rid]
        with tx(request) as c:
            rows = c.execute(
                "select r.id from runs r join sites s on s.id = r.site_id where "
                + " and ".join(where) + " order by r.created_at desc, r.id desc limit %s",
                (*args, limit + 1)).fetchall()
            items = [run_summary(run_row(c, str(x[0]))) for x in rows[:limit]]
            nxt = None
            if len(rows) > limit:
                last = c.execute("select created_at, id from runs where id = %s",
                                 (rows[limit - 1][0],)).fetchone()
                nxt = _cursor_encode(last[0], last[1])
        return {"items": items, "next_cursor": nxt}

    @app.post("/v1/runs/{run_id}/cancel", status_code=202)
    def cancel_run(run_id: str, request: Request, _u: dict = Depends(current_user)):
        with tx(request) as c:
            r = run_row(c, run_id)
            _transition(c, r, "canceled")
        return {"run_id": str(r["id"]), "status": "canceled"}

    def _transition(c, r: dict, target: str, **kw) -> None:
        try:
            transition(c, r["id"], target, **kw)
        except IllegalTransition as e:
            raise ApiError("illegal_transition", {"from": e.current, "to": e.target}) from None

    @app.post("/v1/runs/{run_id}/resume", status_code=202)
    def resume_run(run_id: str, request: Request, _u: dict = Depends(current_user)):
        """Re-enqueue a run whose queue job was lost (D-052). Safe to repeat."""
        import uuid
        with tx(request) as c:
            r = run_row(c, run_id)
            stages = {s["key"]: s["status"] for s in stages_of(c, r["id"])}
        tid, rid = request.state.tenant_id, str(r["id"])
        if r["status"] == "queued":
            job = ("start_run", (tid, rid))
        elif r["status"] in ("measuring", "generating"):
            order = (["crawl", "catalog", "render"] if r["status"] == "measuring"
                     else ["aivis_score", "model_analysis", "build"])
            nxt = next((k for k in order if stages.get(k) in ("pending", "running")), None)
            if not nxt:
                return {"run_id": rid, "status": r["status"], "enqueued": None}
            job = ("run_stage", (tid, rid, nxt))
        else:
            raise ApiError("illegal_transition", {"from": r["status"], "to": "resume"})
        enqueue_after_commit(job[0], *job[1], job_id=f"{rid}:resume:{uuid.uuid4().hex}")
        return {"run_id": rid, "status": r["status"],
                "enqueued": job[1][2] if len(job[1]) > 2 else "start"}

    @app.post("/v1/runs/{run_id}/stages/{key}/retry", status_code=202)
    def retry_stage(run_id: str, key: str, request: Request, _u: dict = Depends(current_user)):
        if key not in ALL_STAGES:
            raise ApiError("not_found", {"resource": "stage", "key": key})
        with tx(request) as c:
            r = run_row(c, run_id)
            st = c.execute("select status from run_stages where run_id = %s and key = %s",
                           (r["id"], key)).fetchone()
            if r["status"] != "failed" or not st or st[0] != "failed":
                raise ApiError("illegal_transition", {"from": r["status"], "to": "retry",
                                                      "stage_status": st[0] if st else None})
            try:
                prepare_retry(c, r["id"], key)
            except IllegalTransition as e:
                raise ApiError("illegal_transition", {"from": e.current, "to": e.target}) from None
        args, job_id = retry_job(request.state.tenant_id, r["id"], key)
        enqueue_after_commit(*args, job_id=job_id)
        return {"run_id": str(r["id"]), "stage": key, "status": "pending"}

    @app.get("/v1/runs/{run_id}/events")
    def run_events(run_id: str, request: Request):
        """SSE: `run` and `stage` events whenever something changes. The stream ends
        when the run needs a person (ready_for_review), fails, or finishes."""
        with tx(request) as c:
            r = run_row(c, run_id)            # 404 before the stream starts
        rid = str(r["id"])

        def snapshot():
            with tx(request) as c:
                rr = run_row(c, rid)
                return run_summary(rr), {s["key"]: s for s in stages_of(c, rid)}

        def stream():
            started = last_beat = time.monotonic()
            prev_run, prev_stages = None, {}
            while True:
                run, stages = snapshot()
                if run != prev_run:
                    yield _sse("run", run)
                    prev_run = run
                for k in STAGE_ORDER:
                    s = stages.get(k)
                    sig = s and (s["status"], s["attempt"], s["error"])
                    if s and sig != prev_stages.get(k):
                        yield _sse("stage", s)
                        prev_stages[k] = sig
                if run["status"] in TERMINAL | {"failed", "ready_for_review"}:
                    yield _sse("end", {"status": run["status"]})
                    return
                now = time.monotonic()
                if now - started > settings.events_max_s:
                    yield _sse("end", {"status": run["status"], "reason": "timeout"})
                    return
                if now - last_beat > EVENTS_HEARTBEAT_S:
                    yield ": keep-alive\n\n"
                    last_beat = now
                time.sleep(EVENTS_POLL_S)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    # ---------------------------------------------------------------- evidence
    @app.get("/v1/runs/{run_id}/questions")
    def questions(run_id: str, request: Request, _u: dict = Depends(current_user)):
        with tx(request) as c:
            r = run_row(c, run_id)
            if not r["question_set_id"]:
                return {"question_set_id": None, "engines": [], "items": [],
                        "captured": 0, "expected": 0}
            qs, engines = c.execute("select questions, engines from question_sets where id = %s",
                                    (r["question_set_id"],)).fetchone()
            latest = {(q, e): (a, t, m) for q, e, a, t, m in c.execute(
                f"select question_id, engine, id, captured_at, brand_mentioned"
                f" from ({LATEST_ANSWERS}) a", {"run": r["id"]})}
        items = []
        for q in qs:
            answers = {}
            for e in engines:
                hit = latest.get((q["question_id"], e))
                answers[e] = ({"answer_id": str(hit[0]), "captured_at": _iso(hit[1]),
                               "brand_mentioned": hit[2]} if hit else None)
            items.append({"question_id": q["question_id"], "question_text": q["question_text"],
                          "is_brand": q.get("is_brand", False), "intent": q.get("intent"),
                          "answers": answers})
        return {"question_set_id": str(r["question_set_id"]), "engines": list(engines),
                "items": items, "captured": len(latest), "expected": len(qs) * len(engines)}

    @app.post("/v1/runs/{run_id}/answers", status_code=201)
    def add_answer(run_id: str, body: AnswerCreate, request: Request,
                   user: dict = Depends(current_user)):
        key = idempotency.require_key(request)
        payload = body.model_dump(mode="json")
        text = body.answer_text.strip()
        if not text:
            raise ApiError("invalid_request", {"field": "answer_text", "reason": "empty"})
        now = datetime.now(timezone.utc)
        captured_at = body.captured_at or now
        if captured_at.tzinfo is None:
            raise ApiError("invalid_request", {"field": "captured_at", "reason": "timezone_required"})
        if captured_at > now + timedelta(minutes=5):
            raise ApiError("invalid_request", {"field": "captured_at", "reason": "in_future"})
        with tx(request) as c:
            replay = idempotency.begin(c, request, key, payload)
            if replay:
                return replay
            r = run_row(c, run_id)
            if r["status"] not in ("awaiting_evidence", "ready_for_review"):
                raise ApiError("answers_closed", {"status": r["status"]})
            if not r["question_set_id"]:
                raise ApiError("not_found", {"resource": "question_set", "run_id": run_id})
            qs, engines = c.execute("select questions, engines from question_sets where id = %s",
                                    (r["question_set_id"],)).fetchone()
            q = next((q for q in qs if q["question_id"] == body.question_id), None)
            if q is None:
                raise ApiError("not_found", {"resource": "question", "id": body.question_id})
            if body.engine not in engines:
                raise ApiError("invalid_request", {"field": "engine", "allowed": list(engines)})
            terms, domain = c.execute(
                "select c.brand_terms, c.brand_domain from sites s join clients c on"
                " c.id = s.client_id where s.id = %s", (r["site_id"],)).fetchone()
            s = score_answer(text, list(terms or []), domain)
            try:
                with c.transaction():
                    aid = c.execute(
                        "insert into ai_answers (tenant_id, run_id, question_id, question_text,"
                        " engine, capture_method, captured_by, captured_at, answer_text,"
                        " brand_mentioned, brand_terms_matched, brand_cited_domain, domains_seen,"
                        " answer_words, scored_by) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,"
                        "%s,%s,%s) returning id",
                        (request.state.tenant_id, r["id"], q["question_id"], q["question_text"],
                         body.engine, body.capture_method, user["id"], captured_at, text,
                         s["brand_mentioned"], s["brand_terms_matched"], s["brand_cited_domain"],
                         s["domains_seen"], s["answer_words"], s["scored_by"])).fetchone()[0]
            except psycopg.errors.UniqueViolation:
                raise ApiError("idempotency_conflict",
                               {"reason": "answer_already_captured_at_this_time"}) from None
            ev = evidence_of(c, r)
            resp = {"answer_id": str(aid), "question_id": q["question_id"], "engine": body.engine,
                    "captured_at": _iso(captured_at), "scoring": s,
                    "captured": ev["captured"], "expected": ev["expected"],
                    "rebuild_needed": r["status"] == "ready_for_review"}
            idempotency.finish(c, request, key, 201, resp, str(aid))
        return JSONResponse(resp, status_code=201)

    @app.post("/v1/runs/{run_id}/answers/{answer_id}/rescore")
    def rescore(run_id: str, answer_id: str, request: Request, _u: dict = Depends(current_user)):
        with tx(request) as c:
            r = run_row(c, run_id)
            row = c.execute("select a.answer_text, cl.brand_terms, cl.brand_domain from ai_answers"
                            " a join runs r on r.id = a.run_id join sites s on s.id = r.site_id"
                            " join clients cl on cl.id = s.client_id where a.id = %s and"
                            " a.run_id = %s", (_uuid(answer_id, "answer_id"), r["id"])).fetchone()
            if not row:
                raise ApiError("not_found", {"resource": "answer", "id": answer_id})
            s = score_answer(row[0], list(row[1] or []), row[2])
            c.execute("update ai_answers set brand_mentioned=%s, brand_terms_matched=%s,"
                      " brand_cited_domain=%s, domains_seen=%s, answer_words=%s, scored_by=%s"
                      " where id = %s",
                      (s["brand_mentioned"], s["brand_terms_matched"], s["brand_cited_domain"],
                       s["domains_seen"], s["answer_words"], s["scored_by"], answer_id))
        return {"answer_id": answer_id, "scoring": s}

    # ---------------------------------------------------------------- build
    @app.post("/v1/runs/{run_id}/build", status_code=202)
    def build(run_id: str, body: BuildRequest, request: Request, _u: dict = Depends(current_user)):
        key = idempotency.require_key(request)
        kinds = list(dict.fromkeys(body.kinds)) if body.kinds else None
        if kinds is not None and (not kinds or set(kinds) - set(BUILD_KINDS)):
            raise ApiError("invalid_request", {"field": "kinds", "allowed": list(BUILD_KINDS)})
        with tx(request) as c:
            replay = idempotency.begin(c, request, key, body.model_dump())
            if replay:
                return replay
            r = run_row(c, run_id)
            if kinds == ["ai_visibility"] and not r["question_set_id"]:
                raise ApiError("invalid_request", {"field": "kinds",
                                                   "reason": "run_has_no_question_set"})
            est = cost_estimate(c, r["id"], kinds or default_kinds(r))
            if not est["within_budget"]:
                raise ApiError("budget_exceeded", {k: est[k] for k in
                                                   ("spent_usd", "ceiling_usd", "budget_usd")})
            try:
                prepare_build(c, r["id"], kinds)
            except IllegalTransition as e:
                raise ApiError("illegal_transition", {"from": e.current, "to": e.target}) from None
            resp = {"run_id": str(r["id"]), "status": "generating",
                    "kinds": kinds or list(BUILD_KINDS)}
            idempotency.finish(c, request, key, 202, resp, str(r["id"]))
        args, job_id = build_job(request.state.tenant_id, r["id"])
        enqueue_after_commit(*args, job_id=job_id)
        return JSONResponse(resp, status_code=202)

    @app.post("/v1/runs/{run_id}/model-outputs", status_code=201)
    def model_output(run_id: str, body: ModelOutputCreate, request: Request,
                     u: dict = Depends(current_user)):
        """A reviewer's edit of a model-written artefact becomes its next version (pending
        review again). Numbers may appear only as {{num:key}} placeholders, rendered from
        the run's numbers with their provenance; a bare number fails unbound_placeholder."""
        key = idempotency.require_key(request)
        with tx(request) as c:
            replay = idempotency.begin(c, request, key, body.model_dump())
            if replay:
                return replay
            r = run_row(c, run_id)
            if r["status"] != "ready_for_review":
                raise ApiError("illegal_transition", {"from": r["status"], "to": "ready_for_review",
                                                      "reason": "edits are made during review"})
            pv = c.execute("select v.id, p.key, v.version from prompt_versions v join prompts p"
                           " on p.id = v.prompt_id where v.id = %s",
                           (_uuid(body.prompt_version_id, "prompt_version_id"),)).fetchone()
            if pv is None:
                raise ApiError("not_found", {"resource": "prompt_version",
                                             "id": body.prompt_version_id})
            if pv[1] != "brief":
                raise ApiError("invalid_request", {"field": "prompt_version_id",
                                                   "reason": "not a brief prompt version"})
            run = load_run(c, r["id"])
            blocks, keys = placeholder_blocks(body.text)
            rows = nc.run_meta(c, r["id"]) + _model_facts(c, run)
            template = (TEMPLATES / "content_brief.html.j2").read_text()
            context = {"client_name": run["name_ar"], "site_url": run["base_url"],
                       "platform": run["platform"] or "custom", "brief": blocks, "topics": None,
                       "prompt_label": f"brief v{pv[2]} · تعديل المراجِع"}
            try:                                   # dry run: reject without making a version
                build_report(MACROS + template, rows, context=context, dynamic_keys=keys,
                             digits=(run["glossary"] or {}).get("digits", "latn"))
            except BuildError as e:
                raise ApiError("unbound_placeholder", {"message": e.detail}) from None
            res = build_artefact(Ctx(c, storage, None, run), "content_brief", template, rows,
                                 context, dynamic_keys=keys, produced_by=f"human:{u['id']}",
                                 prompt_version_id=pv[0], commit=False)
            resp = {"artefact_id": res["artefact_id"], "artefact_version_id": res["version_id"],
                    "version": res["version"], "status": "pending_review",
                    "number_keys": keys}
            idempotency.finish(c, request, key, 201, resp, str(r["id"]))
        return JSONResponse(resp, status_code=201)

    # ---------------------------------------------------------------- artefacts
    def artefact_version(c, artefact_id: str, v: int) -> dict:
        cur = c.execute(
            "select v.id, v.version, v.render_format, v.body_ref, v.build_ok, v.build_error,"
            " v.created_at, a.kind, a.run_id from artefact_versions v join artefacts a on"
            " a.id = v.artefact_id where a.id = %s and v.version = %s and a.deleted_at is null",
            (_uuid(artefact_id, "artefact_id"), v))
        row = cur.fetchone()
        if row is None:
            raise ApiError("not_found", {"resource": "artefact_version",
                                         "artefact_id": artefact_id, "version": v})
        return dict(zip([d.name for d in cur.description], row))

    @app.get("/v1/artefacts/{artefact_id}/versions")
    def versions(artefact_id: str, request: Request, _u: dict = Depends(current_user)):
        with tx(request) as c:
            a = c.execute("select id, kind, run_id from artefacts where id = %s and"
                          " deleted_at is null", (_uuid(artefact_id, "artefact_id"),)).fetchone()
            if not a:
                raise ApiError("not_found", {"resource": "artefact", "id": artefact_id})
            items = []
            for vid, ver, ok, err, fmt, created in c.execute(
                    "select id, version, build_ok, build_error, render_format, created_at from"
                    " artefact_versions where artefact_id = %s order by version desc", (a[0],)):
                approvals = [{"id": str(i), "decision": d, "reviewer_name": n,
                              "reviewer_user_id": str(u), "note": note, "decided_at": _iso(t)}
                             for i, d, n, u, note, t in c.execute(
                                 "select id, decision, reviewer_name_snapshot, reviewer_user_id,"
                                 " note, decided_at from approvals where artefact_version_id = %s"
                                 " order by decided_at desc", (vid,))]
                items.append({"id": str(vid), "version": ver, "build_ok": ok,
                              "build_error": err, "render_format": fmt,
                              "status": version_status(c, vid), "created_at": _iso(created),
                              "approvals": approvals})
        return {"artefact": {"id": str(a[0]), "kind": a[1], "run_id": str(a[2])},
                "items": items}

    @app.get("/v1/artefacts/{artefact_id}/versions/{v}/body")
    def body(artefact_id: str, v: int, request: Request,
             format: Literal["html", "md"] = "html", _u: dict = Depends(current_user)):
        with tx(request) as c:
            av = artefact_version(c, artefact_id, v)
            status = version_status(c, av["id"])
        if not av["build_ok"]:
            raise ApiError("artefact_not_ready", {"reason": "build_failed",
                                                  "build_error": av["build_error"]})
        if format != av["render_format"]:
            raise ApiError("not_found", {"resource": "format", "available": av["render_format"]})
        try:
            data = storage.get(av["body_ref"])
        except Exception:                                  # noqa: BLE001 - missing object
            raise ApiError("evidence_missing", {"ref": av["body_ref"]}) from None
        headers = {"X-Artefact-Version-Id": str(av["id"]), "X-Approval-Status": status,
                   # the body quotes text from crawled sites: nothing in it may load or run
                   "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline';"
                                              " img-src data:; frame-ancestors 'self'"}
        if format == "html":
            return HTMLResponse(data.decode("utf-8"), headers=headers)
        return PlainTextResponse(data.decode("utf-8"), headers=headers,
                                 media_type="text/markdown; charset=utf-8")

    @app.get("/v1/artefacts/{artefact_id}/versions/{v}/numbers")
    def numbers(artefact_id: str, v: int, request: Request, _u: dict = Depends(current_user)):
        with tx(request) as c:
            av = artefact_version(c, artefact_id, v)
            cur = c.execute("select key, value_num, value_text, unit, source_table, source_id,"
                            " source_query, method, measured_at, evidence_ref from numbers"
                            " where artefact_version_id = %s order by key", (av["id"],))
            cols = [d.name for d in cur.description]
            items = [{k: (_num(x) if k == "value_num" else _iso(x)) for k, x in zip(cols, row)}
                     for row in cur.fetchall()]
        return {"artefact_version_id": str(av["id"]), "items": items}

    # ---------------------------------------------------------------- approvals
    @app.post("/v1/approvals", status_code=201)
    def approve(body: ApprovalCreate, request: Request, user: dict = Depends(current_user)):
        key = idempotency.require_key(request)
        if body.decision not in DECISIONS:
            raise ApiError("invalid_request", {"field": "decision", "allowed": sorted(DECISIONS)})
        vid = _uuid(body.artefact_version_id, "artefact_version_id")
        with tx(request) as c:
            replay = idempotency.begin(c, request, key, body.model_dump())
            if replay:
                return replay
            latest = c.execute(
                "select v.id = (select v2.id from artefact_versions v2 where v2.artefact_id ="
                " v.artefact_id order by v2.version desc limit 1) from artefact_versions v"
                " where v.id = %s", (vid,)).fetchone()
            if latest is None:
                raise ApiError("not_found", {"resource": "artefact_version", "id": vid})
            if not latest[0]:
                raise ApiError("artefact_not_ready", {"reason": "superseded_by_newer_version"})
            try:
                # The reviewer is the signed-in user, never a field of the body (D-015).
                a = record_approval(c, tenant_id=request.state.tenant_id,
                                    artefact_version_id=vid, reviewer_user_id=user["id"],
                                    reviewer_name=body.reviewer_name, decision=body.decision,
                                    note=body.note, ip=_client_ip(request),
                                    user_agent=request.headers.get("user-agent"))
            except ApprovalError as e:
                code = e.code if e.code in errors.CODES else "invalid_request"
                raise ApiError(code, {"reason": e.detail}) from None
            resp = {"approval_id": str(a["id"]), "artefact_version_id": vid,
                    "decision": a["decision"], "status": DECISIONS[a["decision"]],
                    "reviewer_name": a["reviewer_name_snapshot"],
                    "reviewer_user_id": str(a["reviewer_user_id"]),
                    "decided_at": _iso(a["decided_at"]), "applied": a["applied"]}
            idempotency.finish(c, request, key, 201, resp, str(a["id"]))
        return JSONResponse(resp, status_code=201)

    # ---------------------------------------------------------------- delivery
    @app.post("/v1/runs/{run_id}/deliver")
    def deliver(run_id: str, body: DeliverRequest, request: Request,
                user: dict = Depends(current_user)):
        key = idempotency.require_key(request)
        if body.channel != "link":
            raise ApiError("invalid_request", {"field": "channel", "allowed": ["link"],
                                               "reason": "email delivery is v2"})
        with tx(request) as c:
            replay = idempotency.begin(c, request, key, body.model_dump())
            if replay:
                return replay
            r = run_row(c, run_id)
            arts = artefacts_of(c, r["id"])
            not_ready = [{"artefact_id": a["id"], "kind": a["kind"],
                          "status": a["latest_version"]["status"] if a["latest_version"] else None}
                         for a in arts if not a["latest_version"]
                         or a["latest_version"]["status"] != "approved"]
            if not arts or not_ready:
                raise ApiError("artefact_not_ready", {"reason": "every artefact must be approved",
                                                      "artefacts": not_ready})
            _transition(c, r, "delivered")
            links = []
            for a in arts:
                ref = c.execute("select body_ref from artefact_versions where id = %s",
                                (a["latest_version"]["id"],)).fetchone()[0]
                links.append({"artefact_id": a["id"], "kind": a["kind"],
                              "version": a["latest_version"]["version"],
                              "url": storage.presign(ref, LINK_TTL_S),
                              "expires_in_s": LINK_TTL_S})
            c.execute("insert into audit_events (tenant_id, actor_user_id, actor_type, entity,"
                      " entity_id, action, detail) values (%s,%s,'user','runs',%s,"
                      "'run.delivered',%s)",
                      (request.state.tenant_id, user["id"], str(r["id"]),
                       Jsonb({"channel": "link", "artefacts": [l["artefact_id"] for l in links]})))
            resp = {"run_id": str(r["id"]), "status": "delivered", "channel": "link",
                    "links": links}
            idempotency.finish(c, request, key, 200, resp, str(r["id"]))
        return JSONResponse(resp)

    return app


def _client_ip(request: Request) -> str | None:
    """The peer address for the approval record, only when it is a real IP."""
    host = request.client.host if request.client else None
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
