"""Worker configuration, from the environment only (non-negotiable 6)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _req(name: str) -> str:
    v = os.environ.get(name)
    if not v:
        raise RuntimeError(f"{name} is not set (see .env.example)")
    return v


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: _req("DATABASE_URL"))
    redis_url: str = field(default_factory=lambda: os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    s3_endpoint: str = field(default_factory=lambda: _req("S3_ENDPOINT"))
    s3_bucket: str = field(default_factory=lambda: os.environ.get("S3_BUCKET", "seo-evidence"))
    s3_access_key: str = field(default_factory=lambda: _req("S3_ACCESS_KEY"))
    s3_secret_key: str = field(default_factory=lambda: _req("S3_SECRET_KEY"))
    renderer_url: str = field(default_factory=lambda: os.environ.get("RENDERER_URL", "http://localhost:3100"))
    user_agent: str = field(default_factory=lambda: _req("CRAWLER_USER_AGENT"))
    # 1 initial attempt + one retry per delay (D-020).
    backoff_s: tuple[float, ...] = field(default_factory=lambda: tuple(
        float(x) for x in os.environ.get("STAGE_BACKOFF_S", "30,120,600").split(",")))
