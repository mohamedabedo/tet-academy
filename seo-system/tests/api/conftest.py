"""API contract tests: a migrated database, in-memory S3, two tenants, a TestClient."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from seo_app.api import ApiSettings, create_app
from seo_app.auth import issue_token
from seo_db import migrate
from seo_worker.queue import RecordingQueue
from seo_worker.storage import Storage

DB, ROLE, PW = "seo_api_test", "seo_api_app", "api-test-only"
SECRET = "test-only-secret-" + "x" * 32
QUESTIONS = [
    {"question_id": "q1", "intent": "best_of", "is_brand": False,
     "question_text": "وش أفضل متجر تمور في الرياض؟"},
    {"question_id": "q2", "intent": "trust", "is_brand": True,
     "question_text": "هل متجر تمر موثوق؟"},
]


def _dsn(base, db, user=None, pw=None):
    p = urlparse(base)
    netloc = f"{user}:{pw}@{p.netloc.rsplit('@', 1)[-1]}" if user else p.netloc
    return urlunparse(p._replace(netloc=netloc, path=f"/{db}"))


@pytest.fixture(scope="session")
def dsns():
    base = os.environ.get("SEO_TEST_ADMIN_DSN") or pytest.fail("SEO_TEST_ADMIN_DSN not set")
    with psycopg.connect(base, autocommit=True) as c:
        c.execute(f'drop database if exists "{DB}" with (force)')
        c.execute(f'create database "{DB}"')
        if not c.execute("select 1 from pg_roles where rolname=%s", (ROLE,)).fetchone():
            c.execute(f"create role {ROLE} login nosuperuser nobypassrls password '{PW}'")
    admin = _dsn(base, DB)
    migrate.upgrade(admin, ROLE)
    return admin, _dsn(base, DB, ROLE, PW)


def _tenant(admin: str, name: str) -> dict:
    """A tenant with a reviewer, a non-reviewer, one client, one site, one question set."""
    with psycopg.connect(admin, autocommit=True) as a:
        t = a.execute("insert into tenants (name) values (%s) returning id", (name,)).fetchone()[0]
        rev, other = uuid.uuid4(), uuid.uuid4()
        a.execute("insert into users (id, tenant_id, email, name_ar, role, is_reviewer) values"
                  " (%s,%s,%s,'سارة','reviewer',true), (%s,%s,%s,'خالد','viewer',false)",
                  (rev, t, f"{rev}@x.test", other, t, f"{other}@x.test"))
        cl = a.execute("insert into clients (tenant_id, name_ar, brand_terms, brand_domain,"
                       " glossary, reviewer_user_id) values (%s,'متجر تمر',%s,'tamr.test',%s,%s)"
                       " returning id", (t, ["متجر تمر", "TAMR"], Jsonb({"digits": "latn"}),
                                         rev)).fetchone()[0]
        site = a.execute("insert into sites (tenant_id, client_id, base_url, platform) values"
                         " (%s,%s,%s,'salla') returning id",
                         (t, cl, f"https://{uuid.uuid4().hex[:8]}.tamr.test/")).fetchone()[0]
        qs = a.execute("insert into question_sets (tenant_id, client_id, name, questions, engines)"
                       " values (%s,%s,'default',%s,%s) returning id",
                       (t, cl, Jsonb(QUESTIONS), ["chatgpt", "gemini"])).fetchone()[0]
    return {"tenant": str(t), "reviewer": str(rev), "analyst": str(other), "client": str(cl),
            "site": str(site), "question_set": str(qs)}


@pytest.fixture()
def world(dsns):
    admin, app_dsn = dsns
    a, b = _tenant(admin, f"A-{uuid.uuid4().hex[:6]}"), _tenant(admin, f"B-{uuid.uuid4().hex[:6]}")
    for t in (a, b):
        t["token"] = issue_token(SECRET, tenant_id=t["tenant"], user_id=t["reviewer"])
        t["analyst_token"] = issue_token(SECRET, tenant_id=t["tenant"], user_id=t["analyst"])
    with mock_aws():
        st = Storage("https://s3.amazonaws.com", "api-test", "x", "y")
        st.s3 = __import__("boto3").client("s3", region_name="us-east-1")
        st.ensure_bucket()
        queue = RecordingQueue()
        pool = ConnectionPool(app_dsn, min_size=1, max_size=4, open=True)
        settings = ApiSettings(database_url=app_dsn, jwt_secret=SECRET, redis_url="redis://none",
                               s3_endpoint="https://s3.amazonaws.com", s3_bucket="api-test",
                               s3_access_key="x", s3_secret_key="y", events_max_s=5)
        app = create_app(settings, queue=queue, storage=st, pool=pool)
        with TestClient(app, raise_server_exceptions=False) as client:
            yield {"admin": admin, "app_dsn": app_dsn, "a": a, "b": b, "client": client,
                   "queue": queue, "storage": st, "settings": settings}
        pool.close()


def auth(t: dict, analyst: bool = False, key: str | None = None) -> dict:
    h = {"Authorization": f"Bearer {t['analyst_token' if analyst else 'token']}"}
    if key is not None:
        h["Idempotency-Key"] = key
    return h


def new_key() -> str:
    return uuid.uuid4().hex
