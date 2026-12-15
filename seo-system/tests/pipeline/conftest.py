"""Fixtures for pipeline tests: a migrated database, in-memory S3, and a seeded site."""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from moto import mock_aws
from psycopg.types.json import Jsonb

from seo_db import migrate
from seo_worker.storage import Storage

DB, ROLE, PW = "seo_pipeline_test", "seo_pipe_app", "pipeline-test-only"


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


@dataclass
class FakeSettings:
    database_url: str
    user_agent: str = "SEOPilotBot/1.0 (+test)"
    renderer_url: str = "http://renderer.test"
    backoff_s: tuple = (30.0, 120.0, 600.0)


@pytest.fixture()
def storage():
    with mock_aws():
        st = Storage("https://s3.amazonaws.com", "evidence-test", "x", "y")
        st.s3 = __import__("boto3").client("s3", region_name="us-east-1")
        st.ensure_bucket()
        yield st


@pytest.fixture()
def site(dsns):
    admin, app = dsns
    with psycopg.connect(admin, autocommit=True) as a:
        t = a.execute("insert into tenants (name) values ('pipeline') returning id").fetchone()[0]
        u = uuid.uuid4()
        a.execute("insert into users (id, tenant_id, email, name_ar, role, is_reviewer)"
                  " values (%s,%s,%s,'سارة','reviewer',true)", (u, t, f"{u}@x.test"))
        cl = a.execute("insert into clients (tenant_id, name_ar, brand_terms, brand_domain, glossary)"
                       " values (%s,'متجر تمر',%s,'tamr.test',%s) returning id",
                       (t, ["متجر تمر", "TAMR"], Jsonb({"digits": "latn"}))).fetchone()[0]
        s = a.execute("insert into sites (tenant_id, client_id, base_url, platform) values"
                      " (%s,%s,%s,'shopify') returning id",
                      (t, cl, f"https://{u.hex[:6]}.tamr.test/")).fetchone()[0]
    return {"admin": admin, "app": app, "tenant": t, "user": u, "client": cl, "site": s,
            "settings": FakeSettings(app)}
