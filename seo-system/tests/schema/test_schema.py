"""Phase 1 schema tests: migrations round-trip and database-enforced rules."""
from __future__ import annotations

import os
from decimal import Decimal
import uuid
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest

from seo_app.db import connect
from seo_db import migrate

DB = "seo_schema_test"
ROLE = "seo_schema_app"
PW = "schema-test-only"

BLUEPRINT_TABLES = {  # section 2: nothing may be trimmed
    "tenants", "users", "clients", "sites", "runs", "run_stages", "pages", "page_facts",
    "render_gaps", "evidence_blobs", "ai_answers", "artefacts", "artefact_versions", "numbers",
    "approvals", "audit_events", "prompts", "prompt_versions", "model_calls",
}


def _dsn(base, db, user=None, pw=None):
    p = urlparse(base)
    netloc = f"{user}:{pw}@{p.netloc.rsplit('@', 1)[-1]}" if user else p.netloc
    return urlunparse(p._replace(netloc=netloc, path=f"/{db}"))


@pytest.fixture(scope="module")
def dsns():
    base = os.environ.get("SEO_TEST_ADMIN_DSN") or pytest.fail("SEO_TEST_ADMIN_DSN not set")
    with psycopg.connect(base, autocommit=True) as c:
        c.execute(f'drop database if exists "{DB}" with (force)')
        c.execute(f'create database "{DB}"')
        if not c.execute("select 1 from pg_roles where rolname=%s", (ROLE,)).fetchone():
            c.execute(f"create role {ROLE} login nosuperuser nobypassrls password '{PW}'")
    return _dsn(base, DB), _dsn(base, DB, ROLE, PW)


def tables(conn):
    return {r[0] for r in conn.execute(
        "select tablename from pg_tables where schemaname='public'").fetchall()}


def test_up_down_up_round_trip(dsns):
    admin, _ = dsns
    assert migrate.upgrade(admin, ROLE) == ["0001", "0002"]
    assert migrate.upgrade(admin, ROLE) == []                    # idempotent
    with psycopg.connect(admin) as c:
        assert BLUEPRINT_TABLES <= tables(c)
    assert migrate.downgrade(admin, ROLE) == ["0002", "0001"]
    with psycopg.connect(admin) as c:
        assert tables(c) == {"schema_migrations"}
        assert not c.execute("select 1 from pg_proc where proname='app_current_tenant'").fetchone()
    assert migrate.upgrade(admin, ROLE) == ["0001", "0002"]


@pytest.fixture()
def seeded(dsns):
    admin, app = dsns
    migrate.upgrade(admin, ROLE)
    with psycopg.connect(admin, autocommit=True) as a:
        t = a.execute("insert into tenants (name) values ('وكالة') returning id").fetchone()[0]
        u = uuid.uuid4()
        a.execute("insert into users (id, tenant_id, email, name_ar, role, is_reviewer)"
                  " values (%s,%s,%s,'سارة','reviewer',true)", (u, t, f"{u}@x.test"))
        cl = a.execute("insert into clients (tenant_id, name_ar) values (%s,'عميل') returning id",
                       (t,)).fetchone()[0]
        s = a.execute("insert into sites (tenant_id, client_id, base_url) values (%s,%s,%s)"
                      " returning id", (t, cl, f"https://{u.hex[:6]}.test/")).fetchone()[0]
    return {"admin": admin, "app": app, "tenant": t, "user": u, "site": s}


def new_run(c, w, **over):
    return c.execute("insert into runs (tenant_id, site_id, requested_by) values (%s,%s,%s)"
                     " returning id", (w["tenant"], w["site"], w["user"])).fetchone()[0]


def test_one_active_run_per_site(seeded):
    with connect(seeded["app"], tenant_id=seeded["tenant"], user_id=seeded["user"]) as c:
        r1 = new_run(c, seeded)
        c.commit()
        with pytest.raises(psycopg.errors.UniqueViolation):
            new_run(c, seeded)
        c.rollback()
        c.execute("update runs set status='delivered' where id=%s", (r1,))
        new_run(c, seeded)  # allowed once the first is finished


def test_runs_have_budget_default(seeded):
    with connect(seeded["app"], tenant_id=seeded["tenant"]) as c:
        rid = new_run(c, seeded)
        assert c.execute("select cost_budget_usd from runs where id=%s",
                         (rid,)).fetchone()[0] == Decimal("0.60")


def test_changes_are_audited_with_actor(seeded):
    with connect(seeded["app"], tenant_id=seeded["tenant"], user_id=seeded["user"]) as c:
        rid = new_run(c, seeded)
        c.execute("update runs set status='canceled' where id=%s", (rid,))
        rows = c.execute("select action, actor_user_id, actor_type, detail from audit_events"
                         " where entity='runs' and entity_id=%s order by id", (str(rid),)).fetchall()
    assert [r[0] for r in rows] == ["runs.insert", "runs.update"]
    assert rows[1][1] == seeded["user"] and rows[1][2] == "user"
    assert rows[1][3] == {"status": "canceled"}


def test_audit_events_are_append_only(seeded):
    with connect(seeded["app"], tenant_id=seeded["tenant"]) as c:
        new_run(c, seeded)
        with pytest.raises(psycopg.Error):
            c.execute("delete from audit_events")


def _version(c, w):
    rid = new_run(c, w)
    art = c.execute("insert into artefacts (tenant_id, run_id, kind) values (%s,%s,"
                    "'technical_audit') returning id", (w["tenant"], rid)).fetchone()[0]
    return c.execute("insert into artefact_versions (tenant_id, artefact_id, version,"
                     " render_format, body_ref, produced_by) values (%s,%s,1,'html','k','builder:v1')"
                     " returning id", (w["tenant"], art)).fetchone()[0]


NUM = ("insert into numbers (tenant_id, artefact_version_id, key, value_num, value_text,"
       " source_table, method, measured_at) values (%s,%s,%s,%s,%s,%s,%s,now())")


@pytest.mark.parametrize("value_num, value_text, source_table, method", [
    (None, None, "pages", "sql_aggregate"),        # no value at all
    (28, None, "made_up_table", "sql_aggregate"),   # unknown source
    (28, None, "pages", "  "),                      # blank method
])
def test_numbers_reject_rows_without_provenance(seeded, value_num, value_text, source_table, method):
    with connect(seeded["app"], tenant_id=seeded["tenant"]) as c:
        v = _version(c, seeded)
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute(NUM, (seeded["tenant"], v, "pages_crawled", value_num, value_text,
                            source_table, method))


def test_numbers_are_immutable_and_not_measured_is_allowed(seeded):
    with connect(seeded["app"], tenant_id=seeded["tenant"]) as c:
        v = _version(c, seeded)
        c.execute(NUM, (seeded["tenant"], v, "ttfb_p50", None, "not_measured", "pages",
                        "not_measured"))
        with pytest.raises(psycopg.Error):
            c.execute("update numbers set value_text='120' where artefact_version_id=%s", (v,))


def test_app_role_cannot_create_tenants_or_edit_prompts(seeded):
    with connect(seeded["app"], tenant_id=seeded["tenant"]) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("insert into tenants (name) values ('x')")
        c.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("insert into prompts (key) values ('analysis')")
