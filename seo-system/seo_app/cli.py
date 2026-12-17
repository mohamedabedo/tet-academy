"""Admin CLI for the API (D-014): issue a v1 access token for an existing user.

  python -m seo_app.cli issue-token --email reviewer@agency.test [--tenant "name"] [--hours 12]

Users are looked up with the migrator DSN, because finding which tenant an email
belongs to crosses tenants. The token itself carries one tenant and one user.
"""
from __future__ import annotations

import argparse
import os

import psycopg

from seo_app.auth import DEFAULT_TTL_S, issue_token


def main() -> None:
    ap = argparse.ArgumentParser(prog="seo_app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("issue-token")
    p.add_argument("--email", required=True)
    p.add_argument("--tenant", help="tenant name, when the email exists in several tenants")
    p.add_argument("--hours", type=float, default=DEFAULT_TTL_S / 3600)
    a = ap.parse_args()
    sql = ("select u.tenant_id, u.id, t.name from users u join tenants t on t.id = u.tenant_id"
           " where u.email = %s and u.deleted_at is null")
    args: list = [a.email]
    if a.tenant:
        sql += " and t.name = %s"
        args.append(a.tenant)
    with psycopg.connect(os.environ["MIGRATOR_DSN"]) as c:
        rows = c.execute(sql, args).fetchall()
    if not rows:
        raise SystemExit("no such user")
    if len(rows) > 1:
        raise SystemExit("email exists in several tenants; pass --tenant: "
                         + ", ".join(r[2] for r in rows))
    print(issue_token(os.environ["JWT_SECRET"], tenant_id=rows[0][0], user_id=rows[0][1],
                      ttl_s=int(a.hours * 3600)))


if __name__ == "__main__":
    main()
