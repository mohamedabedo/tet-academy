"""Tenant-scoped database access.

Every application query runs as the non-privileged app role with
app.tenant_id set, so Postgres RLS (not application code) decides which rows
exist. If the tenant is never set, RLS matches nothing (fail closed).
"""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from typing import Iterator

import psycopg


def _tenant(tenant_id) -> str:
    return str(uuid.UUID(str(tenant_id)))  # rejects anything that is not a UUID


def connect(dsn: str, *, tenant_id, user_id=None, actor_type: str = "user") -> psycopg.Connection:
    """A dedicated connection scoped to one tenant for its whole life.

    Use for workers, scripts and tests. The API uses `tenant_transaction` on
    pooled connections instead, so a scope can never outlive its request.
    """
    conn = psycopg.connect(dsn)
    _set_scope(conn, tenant_id, user_id, actor_type, local=False)
    conn.commit()
    return conn


@contextmanager
def tenant_transaction(conn: psycopg.Connection, *, tenant_id, user_id=None,
                       actor_type: str = "user") -> Iterator[psycopg.Connection]:
    """One transaction scoped to a tenant (D-013): the setting dies with it."""
    with conn.transaction():
        _set_scope(conn, tenant_id, user_id, actor_type, local=True)
        yield conn


def _set_scope(conn, tenant_id, user_id, actor_type, *, local: bool) -> None:
    conn.execute(
        "select set_config('app.tenant_id', %s, %s),"
        " set_config('app.user_id', %s, %s),"
        " set_config('app.actor_type', %s, %s)",
        (_tenant(tenant_id), local,
         str(uuid.UUID(str(user_id))) if user_id else "", local,
         actor_type, local),
    )
