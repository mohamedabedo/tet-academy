"""Plain-SQL migration runner (D-034).

Migrations live in seo_db/migrations as NNNN_name.up.sql / NNNN_name.down.sql.
Each file runs in its own transaction and is recorded in schema_migrations.
`{{app_role}}` in a file is replaced by the quoted application role name.

Run as a role that owns the schema and bypasses RLS (the migrator), never as
the application role.

    python -m seo_db.migrate up   --dsn $MIGRATOR_DSN --app-role seo_app
    python -m seo_db.migrate down --dsn $MIGRATOR_DSN --app-role seo_app [--to 0000]
"""
from __future__ import annotations

import argparse
import os
import pathlib
import re

import psycopg
from psycopg import sql

MIGRATIONS = pathlib.Path(__file__).parent / "migrations"
_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.(up|down)\.sql$")


def _files(direction: str) -> list[tuple[str, pathlib.Path]]:
    out = []
    for p in MIGRATIONS.iterdir():
        m = _NAME.match(p.name)
        if m and m.group(2) == direction:
            out.append((m.group(1), p))
    return sorted(out)


def _render(path: pathlib.Path, app_role: str, conn: psycopg.Connection) -> str:
    role = sql.Identifier(app_role).as_string(conn)
    return path.read_text().replace("{{app_role}}", role)


def _bookkeeping(conn: psycopg.Connection) -> set[str]:
    conn.execute(
        "create table if not exists schema_migrations ("
        " version text primary key, applied_at timestamptz not null default now())"
    )
    return {r[0] for r in conn.execute("select version from schema_migrations")}


def upgrade(dsn: str, app_role: str) -> list[str]:
    """Apply every pending migration in order. Returns the versions applied."""
    applied = []
    with psycopg.connect(dsn, autocommit=True) as conn:
        done = _bookkeeping(conn)
        for version, path in _files("up"):
            if version in done:
                continue
            with conn.transaction():
                conn.execute(_render(path, app_role, conn))
                conn.execute("insert into schema_migrations (version) values (%s)", (version,))
            applied.append(version)
    return applied


def downgrade(dsn: str, app_role: str, to: str = "0000") -> list[str]:
    """Revert applied migrations newer than `to`, newest first."""
    reverted = []
    with psycopg.connect(dsn, autocommit=True) as conn:
        done = _bookkeeping(conn)
        for version, path in reversed(_files("down")):
            if version not in done or version <= to:
                continue
            with conn.transaction():
                conn.execute(_render(path, app_role, conn))
                conn.execute("delete from schema_migrations where version = %s", (version,))
            reverted.append(version)
    return reverted


def main() -> None:
    ap = argparse.ArgumentParser(prog="seo_db.migrate")
    ap.add_argument("direction", choices=["up", "down"])
    ap.add_argument("--dsn", default=os.environ.get("MIGRATOR_DSN"))
    ap.add_argument("--app-role", default=os.environ.get("APP_DB_ROLE", "seo_app"))
    ap.add_argument("--to", default="0000")
    a = ap.parse_args()
    if not a.dsn:
        ap.error("--dsn or MIGRATOR_DSN is required")
    if a.direction == "up":
        print("applied:", upgrade(a.dsn, a.app_role) or "nothing pending")
    else:
        print("reverted:", downgrade(a.dsn, a.app_role, a.to) or "nothing to revert")


if __name__ == "__main__":
    main()
