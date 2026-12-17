"""Enqueueing from outside the worker (API, CLI): a synchronous arq client.

The worker itself uses arq_app.ArqQueue on its own event loop. Callers here are
synchronous (FastAPI runs sync handlers in a thread pool; the CLI is a script),
so each enqueue runs a short event loop of its own.
"""
from __future__ import annotations

import asyncio

from arq import create_pool
from arq.connections import RedisSettings


class ArqClientQueue:
    def __init__(self, redis_url: str):
        self.redis = RedisSettings.from_dsn(redis_url)

    def enqueue(self, fn: str, *args, defer_s: float = 0, job_id: str | None = None) -> None:
        async def go():
            pool = await create_pool(self.redis)
            try:
                await pool.enqueue_job(fn, *args, _job_id=job_id, _defer_by=defer_s or None)
            finally:
                await pool.aclose()
        asyncio.run(go())


class RecordingQueue:
    """For tests: remembers what would have been enqueued."""

    def __init__(self):
        self.jobs: list[tuple] = []

    def enqueue(self, fn: str, *args, defer_s: float = 0, job_id: str | None = None) -> None:
        self.jobs.append((fn, args, job_id))
