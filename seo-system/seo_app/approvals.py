"""The approval gate (non-negotiable 2).

An approval is valid only with a typed reviewer name and a reviewer user of
the same tenant with is_reviewer = true. It is bound to one
artefact_version_id; a new version has no approvals, so it is pending_review.
`applied` is never set: the schema forbids it in v1.

The database enforces the same rules (trigger + constraints); this service
turns them into clean error codes before the database has to.
"""
from __future__ import annotations

import psycopg

DECISIONS = {"approve": "approved", "reject": "rejected", "request_changes": "changes_requested"}


class ApprovalError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def record_approval(conn: psycopg.Connection, *, tenant_id, artefact_version_id,
                    reviewer_user_id, reviewer_name, decision: str, note: str | None = None,
                    ip: str | None = None, user_agent: str | None = None) -> dict:
    name = (reviewer_name or "").strip()
    if not name:
        raise ApprovalError("approval_requires_reviewer", "typed reviewer name is required")
    if reviewer_user_id is None:
        raise ApprovalError("approval_requires_reviewer", "reviewer_user_id is required")
    if decision not in DECISIONS:
        raise ApprovalError("invalid_decision", f"decision must be one of {sorted(DECISIONS)}")

    with conn.transaction():  # a savepoint when already inside a transaction
        # RLS hides users of other tenants, so a foreign reviewer is simply not found.
        reviewer = conn.execute(
            "select 1 from users where id = %s and tenant_id = %s and is_reviewer"
            " and deleted_at is null",
            (reviewer_user_id, tenant_id),
        ).fetchone()
        if reviewer is None:
            raise ApprovalError("approval_requires_reviewer",
                                "user is not a reviewer in this tenant")

        version = conn.execute(
            "select build_ok from artefact_versions where id = %s", (artefact_version_id,)
        ).fetchone()
        if version is None:
            raise ApprovalError("not_found", "artefact version not found")
        if not version[0]:
            raise ApprovalError("artefact_not_ready", "this version failed its build")

        cur = conn.execute(
            "insert into approvals (tenant_id, artefact_version_id, decision, reviewer_user_id,"
            " reviewer_name_snapshot, note, ip, user_agent)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s) returning *",
            (tenant_id, artefact_version_id, decision, reviewer_user_id, name, note, ip,
             user_agent),
        )
        row = cur.fetchone()
        return dict(zip([c.name for c in cur.description], row))


def version_status(conn: psycopg.Connection, artefact_version_id) -> str:
    """pending_review unless this exact version has a decision; the latest wins."""
    row = conn.execute(
        "select decision from approvals where artefact_version_id = %s"
        " order by decided_at desc limit 1",
        (artefact_version_id,),
    ).fetchone()
    return DECISIONS[row[0]] if row else "pending_review"
