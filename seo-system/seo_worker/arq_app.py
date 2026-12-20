"""arq worker entry point: `arq seo_worker.arq_app.WorkerSettings`.

Jobs are thin async wrappers that run the synchronous Runner in a thread.
Deterministic job ids make enqueueing idempotent: arq refuses a second job
with an id that is queued, running or still has a stored result.
"""
from __future__ import annotations

import asyncio

from arq import create_pool
from arq.connections import RedisSettings

from seo_gateway.providers import from_env as provider_from_env
from seo_worker.config import Settings
from seo_worker.runner import Runner


class ArqQueue:
    def __init__(self, pool, loop):
        self.pool, self.loop = pool, loop

    def enqueue(self, fn, *args, defer_s=0, job_id=None):
        fut = asyncio.run_coroutine_threadsafe(
            self.pool.enqueue_job(fn, *args, _job_id=job_id, _defer_by=defer_s or None), self.loop)
        fut.result(timeout=30)


async def startup(ctx):
    settings = Settings()
    ctx["runner"] = Runner(settings, ArqQueue(ctx["redis"], asyncio.get_running_loop()),
                           provider=provider_from_env())


async def start_run(ctx, tenant_id, run_id):
    await asyncio.to_thread(ctx["runner"].start_run, tenant_id, run_id)


async def run_stage(ctx, tenant_id, run_id, key):
    await asyncio.to_thread(ctx["runner"].run_stage, tenant_id, run_id, key)


async def request_build(ctx, tenant_id, run_id):
    await asyncio.to_thread(ctx["runner"].request_build, tenant_id, run_id)


async def enqueue(fn: str, *args, job_id: str | None = None):
    """Used by the API (Phase 3) to hand work to the worker."""
    pool = await create_pool(RedisSettings.from_dsn(Settings().redis_url))
    try:
        return await pool.enqueue_job(fn, *args, _job_id=job_id)
    finally:
        await pool.aclose()


class WorkerSettings:
    functions = [start_run, run_stage, request_build]
    on_startup = startup
    max_jobs = 4
    job_timeout = 60 * 30            # a 60-page crawl at polite delays fits easily
    max_tries = 1                    # retries are ours (stage-aware), not arq's
    redis_settings = RedisSettings.from_dsn(__import__("os").environ.get("REDIS_URL",
                                                                         "redis://localhost:6379/0"))
