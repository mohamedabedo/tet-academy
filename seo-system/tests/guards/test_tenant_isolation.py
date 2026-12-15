"""Tenant isolation guard (non-negotiable 4).

GUARD FILE. Must never regress; never edited to make it pass.

Every table carries tenant_id with RLS enabled and forced. Under RLS, a
connection scoped to tenant A sees none of tenant B's rows in any table,
cannot write rows for tenant B, and a connection with no tenant set sees
nothing (fail closed).
"""
from __future__ import annotations

import psycopg
import pytest

from .conftest import seed_artefact_version, seed_run, seed_tenant, seed_user, tenant_conn

# Tables that legitimately have no tenant_id column.
NO_TENANT_COLUMN = {"tenants", "schema_migrations"}
# Tables RLS does not apply to (migration bookkeeping only).
NO_RLS = {"schema_migrations"}


def public_tables(admin):
    return [r[0] for r in admin.execute(
        "select tablename from pg_tables where schemaname = 'public' order by 1").fetchall()]


def test_every_table_has_tenant_id(admin):
    tables = public_tables(admin)
    assert tables, "no tables: migrations did not run"
    missing = [t for t in tables if t not in NO_TENANT_COLUMN and not admin.execute(
        "select 1 from information_schema.columns where table_schema='public'"
        " and table_name=%s and column_name='tenant_id'", (t,)).fetchone()]
    assert missing == [], f"tables without tenant_id: {missing}"


def test_rls_enabled_and_forced_on_every_table(admin):
    rows = admin.execute(
        "select c.relname, c.relrowsecurity, c.relforcerowsecurity from pg_class c"
        " join pg_namespace n on n.oid = c.relnamespace"
        " where n.nspname = 'public' and c.relkind = 'r'").fetchall()
    bad = [r[0] for r in rows if r[0] not in NO_RLS and not (r[1] and r[2])]
    assert bad == [], f"RLS not enabled+forced on: {bad}"


def test_app_role_is_not_privileged(guard_db):
    _, app_dsn = guard_db
    with psycopg.connect(app_dsn) as c:
        su, bypass = c.execute(
            "select rolsuper, rolbypassrls from pg_roles where rolname = current_user").fetchone()
    assert not su and not bypass


@pytest.fixture()
def two_tenants(guard_db, admin):
    _, app_dsn = guard_db
    out = {"app_dsn": app_dsn}
    for label in ("A", "B"):
        t = seed_tenant(admin, f"tenant {label}")
        u = seed_user(admin, t, is_reviewer=True)
        run = seed_run(admin, t, requested_by=u)
        seed_artefact_version(admin, t, run)
        out[label] = t
    return out


def test_tenant_a_cannot_read_tenant_b_rows_in_any_table(two_tenants, admin):
    a, b = two_tenants["A"], two_tenants["B"]
    leaks = {}
    with tenant_conn(two_tenants["app_dsn"], a) as c:
        for t in public_tables(admin):
            if t in NO_RLS:
                continue
            col = "id" if t == "tenants" else "tenant_id"
            n = c.execute(f'select count(*) from "{t}" where {col} = %s', (b,)).fetchone()[0]
            if n:
                leaks[t] = n
        # sanity: A does see its own data
        assert c.execute("select count(*) from runs").fetchone()[0] >= 1
        assert c.execute("select count(*) from runs where tenant_id <> %s", (a,)).fetchone()[0] == 0
    assert leaks == {}, f"tenant A read tenant B rows: {leaks}"


def test_tenant_a_cannot_write_rows_for_tenant_b(two_tenants):
    a, b = two_tenants["A"], two_tenants["B"]
    with tenant_conn(two_tenants["app_dsn"], a) as c:
        with pytest.raises(psycopg.Error):
            c.execute("insert into clients (tenant_id, name_ar) values (%s, 'دخيل')", (b,))


def test_no_tenant_set_sees_nothing(two_tenants):
    with psycopg.connect(two_tenants["app_dsn"]) as c:
        try:
            n = c.execute("select count(*) from runs").fetchone()[0]
        except psycopg.Error:
            return  # erroring is an acceptable fail-closed outcome
        assert n == 0
