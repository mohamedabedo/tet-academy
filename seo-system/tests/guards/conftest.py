"""Shared fixtures for the guard tests.

GUARD FILE. These tests must never regress, and they are not edited to make
them pass. Change the code under test instead.

The database fixtures use a real Postgres 16. RLS is only meaningful for a
role that is neither a superuser nor BYPASSRLS, so every assertion about
isolation runs as a dedicated non-superuser application role. Seeding runs as
the admin (superuser) connection, which bypasses RLS by design.

Required environment:
  SEO_TEST_ADMIN_DSN  superuser DSN to a maintenance database, e.g.
                      postgresql://postgres@localhost:5432/postgres
A missing DSN is a test failure, never a skip: a guard that silently skips
guards nothing.
"""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest

GUARD_DB = "seo_guard_test"
APP_ROLE = "seo_guard_app"
APP_PASSWORD = "guard-only-not-a-secret"


def _admin_dsn() -> str:
    dsn = os.environ.get("SEO_TEST_ADMIN_DSN")
    if not dsn:
        pytest.fail("SEO_TEST_ADMIN_DSN is not set: guard tests need a real Postgres")
    return dsn


def _with_db(dsn: str, dbname: str, user: str | None = None, password: str | None = None) -> str:
    p = urlparse(dsn)
    netloc = p.netloc
    if user is not None:
        host = netloc.rsplit("@", 1)[-1]
        netloc = f"{user}:{password}@{host}" if password else f"{user}@{host}"
    return urlunparse(p._replace(netloc=netloc, path=f"/{dbname}"))


@pytest.fixture(scope="session")
def guard_db():
    """Create a fresh database, migrate it up, and yield (admin_dsn, app_dsn)."""
    from seo_db import migrate  # the code under test

    admin = _admin_dsn()
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f'drop database if exists "{GUARD_DB}" with (force)')
        c.execute(f'create database "{GUARD_DB}"')
        exists = c.execute("select 1 from pg_roles where rolname = %s", (APP_ROLE,)).fetchone()
        if not exists:
            c.execute(
                f"create role {APP_ROLE} login nosuperuser nobypassrls password '{APP_PASSWORD}'"
            )
    admin_dsn = _with_db(admin, GUARD_DB)
    app_dsn = _with_db(admin, GUARD_DB, APP_ROLE, APP_PASSWORD)

    migrate.upgrade(admin_dsn, app_role=APP_ROLE)
    yield admin_dsn, app_dsn


@pytest.fixture()
def admin(guard_db):
    admin_dsn, _ = guard_db
    with psycopg.connect(admin_dsn, autocommit=True) as c:
        yield c


def tenant_conn(app_dsn: str, tenant_id):
    """A connection as the app role, scoped to one tenant via the code under test."""
    from seo_app.db import connect

    return connect(app_dsn, tenant_id=tenant_id)


# ---------- seeding helpers (admin connection, blueprint column names) ----------

def seed_tenant(admin, name: str) -> uuid.UUID:
    return admin.execute(
        "insert into tenants (name) values (%s) returning id", (name,)
    ).fetchone()[0]


def seed_user(admin, tenant_id, *, is_reviewer: bool, name_ar: str = "مراجع") -> uuid.UUID:
    uid = uuid.uuid4()
    admin.execute(
        "insert into users (id, tenant_id, email, name_ar, role, is_reviewer)"
        " values (%s, %s, %s, %s, %s, %s)",
        (uid, tenant_id, f"{uid}@example.test", name_ar,
         "reviewer" if is_reviewer else "viewer", is_reviewer),
    )
    return uid


def seed_run(admin, tenant_id, requested_by) -> uuid.UUID:
    client_id = admin.execute(
        "insert into clients (tenant_id, name_ar) values (%s, %s) returning id",
        (tenant_id, "عميل اختبار"),
    ).fetchone()[0]
    site_id = admin.execute(
        "insert into sites (tenant_id, client_id, base_url) values (%s, %s, %s) returning id",
        (tenant_id, client_id, f"https://{uuid.uuid4().hex[:8]}.example.test/"),
    ).fetchone()[0]
    return admin.execute(
        "insert into runs (tenant_id, site_id, requested_by) values (%s, %s, %s) returning id",
        (tenant_id, site_id, requested_by),
    ).fetchone()[0]


def seed_artefact_version(admin, tenant_id, run_id, *, artefact_id=None, version: int = 1,
                          build_ok: bool = True):
    if artefact_id is None:
        artefact_id = admin.execute(
            "insert into artefacts (tenant_id, run_id, kind) values (%s, %s, 'technical_audit')"
            " returning id",
            (tenant_id, run_id),
        ).fetchone()[0]
    version_id = admin.execute(
        "insert into artefact_versions (tenant_id, artefact_id, version, render_format, body_ref,"
        " produced_by, build_ok) values (%s, %s, %s, 'html', %s, 'builder:test', %s) returning id",
        (tenant_id, artefact_id, version, f"t/{tenant_id}/a/{artefact_id}/v{version}.html", build_ok),
    ).fetchone()[0]
    return artefact_id, version_id
