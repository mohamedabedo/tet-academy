"""Stage execution, retries, and run lifecycle.

* POST /v1/runs creates runs + run_stages(pending) and enqueues `start_run`;
  no work happens inside the HTTP request (blueprint 3.5).
* Each stage runs as its own job. Job ids are deterministic
  (`<run>:<stage>:<attempt>`), so the queue never holds the same attempt twice.
* 1 attempt + one retry per configured backoff (30s, 2m, 10m by default; D-020).
  Deterministic errors (robots, protection, budget, unbound placeholders) are
  not retried: retrying cannot change them.
* Every run status change goes through seo_core.run_state.transition.
"""
from __future__ import annotations

import time
import traceback
import uuid
from typing import Protocol

from psycopg.types.json import Jsonb

from seo_app.db import connect
from seo_core.run_state import IllegalTransition, transition
from seo_worker.stages import STAGES, Ctx, StageError, load_run
from seo_worker.storage import Storage

ALL_STAGES = ["crawl", "catalog", "render", "aivis_score", "model_analysis", "build"]
MEASURING = ["crawl", "catalog", "render"]
GENERATING = ["aivis_score", "model_analysis", "build"]
NEXT = {"crawl": "catalog", "catalog": "render", "render": None,
        "aivis_score": "model_analysis", "model_analysis": "build", "build": None}


class Queue(Protocol):
    def enqueue(self, fn: str, *args, defer_s: float = 0, job_id: str | None = None) -> None: ...


# ------------------------------------------------------------------ run creation
def create_run(conn, *, tenant_id, site_id, requested_by, question_set_id=None,
               idempotency_key=None, commit: bool = True) -> str:
    rid = conn.execute(
        "insert into runs (tenant_id, site_id, requested_by, question_set_id, idempotency_key)"
        " values (%s,%s,%s,%s,%s) returning id",
        (tenant_id, site_id, requested_by, question_set_id, idempotency_key)).fetchone()[0]
    with conn.cursor() as cur:
        cur.executemany("insert into run_stages (tenant_id, run_id, key, status)"
                        " values (%s,%s,%s,'pending')", [(tenant_id, rid, k) for k in ALL_STAGES])
    if commit:
        conn.commit()
    return str(rid)


# ------------------------------------------------------------------ state changes
# Split from enqueueing so the API can make the change inside its own request
# transaction (actor = the user) and enqueue only after it commits (blueprint 3.5).
BUILD_KINDS = ("technical_audit", "ai_visibility", "content_brief")


def prepare_build(conn, run_id, kinds: list[str] | None = None) -> None:
    transition(conn, run_id, "generating")
    conn.execute("update run_stages set status = 'pending', attempt = 0, error_code = null,"
                 " error_detail = null, metrics = null where run_id = %s and key = any(%s)",
                 (run_id, GENERATING))
    if kinds:
        # stage_build reads the request from here; run_stage replaces it with results.
        conn.execute("update run_stages set metrics = %s where run_id = %s and key = 'build'",
                     (Jsonb({"requested_kinds": list(kinds)}), run_id))


def build_job(tenant_id, run_id) -> tuple[tuple, str]:
    """(job args, job id). A fresh id per request: each build is a new cycle (D-052)."""
    return (("run_stage", str(tenant_id), str(run_id), "aivis_score"),
            f"{run_id}:aivis_score:build:{uuid.uuid4().hex}")


def prepare_retry(conn, run_id, key: str) -> None:
    from seo_core.run_state import STAGE_PHASE
    transition(conn, run_id, STAGE_PHASE[key])
    conn.execute("update run_stages set status = 'pending', attempt = 0, error_code = null,"
                 " error_detail = null where run_id = %s and key = %s", (run_id, key))


def retry_job(tenant_id, run_id, key: str) -> tuple[tuple, str]:
    return (("run_stage", str(tenant_id), str(run_id), key),
            f"{run_id}:{key}:retry:{uuid.uuid4().hex}")


# ------------------------------------------------------------------ jobs
class Runner:
    def __init__(self, settings, queue: Queue, storage: Storage | None = None,
                 sleep=time.sleep, provider=None):
        # provider: the model gateway's Provider. Passed in explicitly (the arq worker
        # builds it from env); None means model steps are skipped and say so.
        self.provider = provider
        self.settings = settings
        self.queue = queue
        self.storage = storage or Storage.from_settings(settings)
        self.sleep = sleep

    def conn(self, tenant_id):
        return connect(self.settings.database_url, tenant_id=tenant_id, actor_type="system")

    def start_run(self, tenant_id, run_id) -> None:
        with self.conn(tenant_id) as c:
            try:
                transition(c, run_id, "measuring")
            except IllegalTransition:
                return                                  # already started or canceled
            c.commit()
        self.queue.enqueue("run_stage", str(tenant_id), str(run_id), "crawl",
                           job_id=f"{run_id}:crawl:1")

    def request_build(self, tenant_id, run_id, kinds: list[str] | None = None) -> None:
        """awaiting_evidence / ready_for_review / failed -> generating, then score + build."""
        with self.conn(tenant_id) as c:
            prepare_build(c, run_id, kinds)             # raises IllegalTransition -> 409
            c.commit()
        args, job_id = build_job(tenant_id, run_id)
        self.queue.enqueue(*args, job_id=job_id)

    def retry_stage(self, tenant_id, run_id, key: str) -> None:
        """Screen 5's retry button (D-021): only while the run is failed."""
        with self.conn(tenant_id) as c:
            prepare_retry(c, run_id, key)
            c.commit()
        args, job_id = retry_job(tenant_id, run_id, key)
        self.queue.enqueue(*args, job_id=job_id)

    def resume(self, tenant_id, run_id) -> str | None:
        """Re-enqueue the first unfinished stage of an active run whose job was lost
        (worker crash, Redis flush). Safe to call any time: run_stage skips done stages."""
        with self.conn(tenant_id) as c:
            status = c.execute("select status from runs where id = %s", (run_id,)).fetchone()[0]
            if status == "queued":                      # the start job itself was lost
                self.queue.enqueue("start_run", str(tenant_id), str(run_id),
                                   job_id=f"{run_id}:start:resume:{uuid.uuid4().hex}")
                return "start"
            order = {"measuring": MEASURING, "generating": GENERATING}.get(status)
            if not order:
                return None
            done = dict(c.execute("select key, status from run_stages where run_id = %s",
                                  (run_id,)).fetchall())
        nxt = next((k for k in order if done.get(k) in ("pending", "running")), None)
        if nxt:
            self.queue.enqueue("run_stage", str(tenant_id), str(run_id), nxt,
                               job_id=f"{run_id}:{nxt}:resume:{uuid.uuid4().hex}")
        return nxt

    def run_stage(self, tenant_id, run_id, key: str) -> None:
        with self.conn(tenant_id) as c:
            run = load_run(c, run_id)
            if run["status"] in ("canceled", "delivered", "failed"):
                c.execute("update run_stages set status = 'skipped' where run_id = %s and key = %s"
                          " and status = 'pending'", (run_id, key))
                c.commit()
                return
            stage = c.execute("select status, attempt from run_stages where run_id = %s and"
                              " key = %s for update", (run_id, key)).fetchone()
            if stage[0] in ("done", "skipped"):
                c.commit()
                return self._advance(c, run, key)
            if key == "aivis_score" and not run["question_set_id"]:
                c.execute("update run_stages set status = 'skipped', finished_at = now()"
                          " where run_id = %s and key = %s", (run_id, key))
                c.commit()
                return self._advance(c, run, key)

            attempt = stage[1] + 1
            c.execute("update run_stages set status = 'running', attempt = %s, started_at = now(),"
                      " finished_at = null, error_code = null, error_detail = null"
                      " where run_id = %s and key = %s", (attempt, run_id, key))
            c.commit()
            t0 = time.monotonic()
            try:
                metrics = STAGES[key](Ctx(c, self.storage, self.settings, run, self.provider))
            except Exception as e:      # noqa: BLE001 - every failure is recorded, then classified
                c.rollback()
                err = e if isinstance(e, StageError) else StageError(
                    "stage_failed", f"{type(e).__name__}: {e}", retryable=True)
                return self._failed(c, run, key, attempt, err, traceback.format_exc(limit=5))
            metrics = {**(metrics or {}), "duration_s": round(time.monotonic() - t0, 1)}
            # A stage that had nothing to do says why and is recorded as skipped.
            status = "skipped" if "skipped" in metrics else "done"
            c.execute("update run_stages set status = %s, finished_at = now(), metrics = %s"
                      " where run_id = %s and key = %s", (status, Jsonb(metrics), run_id, key))
            c.execute("insert into audit_events (tenant_id, actor_type, entity, entity_id, action,"
                      " detail) values (%s,'system','run_stages',%s,'stage.done',%s)",
                      (tenant_id, f"{run_id}:{key}", Jsonb(metrics)))
            c.commit()
            self._advance(c, run, key)

    # -------------------------------------------------------------- internals
    def _failed(self, c, run, key, attempt, err: StageError, tb: str) -> None:
        backoff = self.settings.backoff_s
        retry = err.retryable and attempt <= len(backoff)
        detail = {"message": err.detail[:2000], "attempt": attempt,
                  "retry_in_s": backoff[attempt - 1] if retry else None, "trace": tb[-3000:]}
        c.execute("update run_stages set status = %s, finished_at = now(), error_code = %s,"
                  " error_detail = %s where run_id = %s and key = %s",
                  ("pending" if retry else "failed", err.code, Jsonb(detail), run["id"], key))
        c.execute("insert into audit_events (tenant_id, actor_type, entity, entity_id, action, detail)"
                  " values (%s,'system','run_stages',%s,%s,%s)",
                  (run["tenant_id"], f"{run['id']}:{key}",
                   "stage.retry_scheduled" if retry else "stage.failed",
                   Jsonb({"code": err.code, "attempt": attempt, "message": err.detail[:500]})))
        if not retry:
            try:
                transition(c, run["id"], "failed", error_code=err.code,
                           error_detail={"stage": key, "message": err.detail[:2000]})
            except IllegalTransition:
                pass                                    # canceled meanwhile
        c.commit()
        if retry:
            # The failed attempt's start time is unique per attempt across rebuild cycles,
            # and identical if this same failure is processed twice -> dedup holds.
            started = c.execute("select extract(epoch from started_at) from run_stages where"
                                " run_id = %s and key = %s", (run["id"], key)).fetchone()[0]
            self.queue.enqueue("run_stage", str(run["tenant_id"]), str(run["id"]), key,
                               defer_s=backoff[attempt - 1],
                               job_id=f"{run['id']}:{key}:{attempt + 1}:{started}")

    def _advance(self, c, run, key) -> None:
        nxt = NEXT[key]
        rid, tid = str(run["id"]), str(run["tenant_id"])
        if nxt:
            # Keyed on when `key` finished: a replayed completion re-enqueues the same id
            # (dropped as a duplicate), while a rebuild cycle gets a fresh one.
            fin = c.execute("select extract(epoch from finished_at) from run_stages where"
                            " run_id = %s and key = %s", (rid, key)).fetchone()[0]
            self.queue.enqueue("run_stage", tid, rid, nxt, job_id=f"{rid}:{nxt}:after:{key}:{fin}")
            return
        try:
            if key == "render":
                transition(c, rid, "awaiting_evidence")
                c.execute("update run_stages set status = %s where run_id = %s and key ="
                          " 'aivis_score' and status = 'pending'",
                          ("awaiting_input" if run["question_set_id"] else "skipped", rid))
            elif key == "build":
                transition(c, rid, "ready_for_review")
            c.commit()
        except IllegalTransition:
            c.rollback()


# ------------------------------------------------------------------ queues
class InlineQueue:
    """Runs jobs in-process, in order, honouring defers by sleeping. For the CLI
    demo and tests; production uses ArqQueue. Same Runner either way."""

    def __init__(self, sleep=time.sleep):
        self.jobs: list[tuple] = []
        self.seen: set[str] = set()
        self.sleep = sleep
        self.runner: Runner | None = None

    def enqueue(self, fn, *args, defer_s=0, job_id=None):
        if job_id and job_id in self.seen:
            return
        if job_id:
            self.seen.add(job_id)
        self.jobs.append((fn, args, defer_s))

    def drain(self):
        while self.jobs:
            fn, args, defer = self.jobs.pop(0)
            if defer:
                self.sleep(defer)
            getattr(self.runner, fn)(*args)
