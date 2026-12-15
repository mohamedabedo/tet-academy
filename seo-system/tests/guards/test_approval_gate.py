"""Approval gate guard (non-negotiable 2).

GUARD FILE. Must never regress; never edited to make it pass.

An approval needs a typed reviewer name AND a reviewer_user_id whose user has
is_reviewer = true in the same tenant. It carries a timestamp and is bound to
one artefact_version_id: a new version starts at pending_review. In v1,
applied is false always and cannot be made true by any path, including raw SQL.
"""
from __future__ import annotations

import psycopg
import pytest

from seo_app.approvals import ApprovalError, record_approval, version_status

from .conftest import seed_artefact_version, seed_run, seed_tenant, seed_user, tenant_conn


@pytest.fixture()
def world(guard_db, admin):
    _, app_dsn = guard_db
    t = seed_tenant(admin, "وكالة أ")
    reviewer = seed_user(admin, t, is_reviewer=True, name_ar="سارة")
    viewer = seed_user(admin, t, is_reviewer=False, name_ar="عمر")
    run = seed_run(admin, t, requested_by=reviewer)
    artefact_id, v1 = seed_artefact_version(admin, t, run, version=1)
    return {"app_dsn": app_dsn, "tenant": t, "reviewer": reviewer, "viewer": viewer,
            "run": run, "artefact": artefact_id, "v1": v1}


def approve(w, conn, **over):
    args = dict(tenant_id=w["tenant"], artefact_version_id=w["v1"],
                reviewer_user_id=w["reviewer"], reviewer_name="سارة", decision="approve")
    args.update(over)
    return record_approval(conn, **args)


@pytest.mark.parametrize("name", ["", "   ", None])
def test_no_typed_name_is_rejected(world, name):
    with tenant_conn(world["app_dsn"], world["tenant"]) as c:
        with pytest.raises(ApprovalError) as e:
            approve(world, c, reviewer_name=name)
        assert e.value.code == "approval_requires_reviewer"
        assert version_status(c, world["v1"]) == "pending_review"


def test_no_reviewer_user_is_rejected(world):
    with tenant_conn(world["app_dsn"], world["tenant"]) as c:
        with pytest.raises(ApprovalError) as e:
            approve(world, c, reviewer_user_id=None)
        assert e.value.code == "approval_requires_reviewer"


def test_non_reviewer_user_is_rejected(world):
    with tenant_conn(world["app_dsn"], world["tenant"]) as c:
        with pytest.raises(ApprovalError) as e:
            approve(world, c, reviewer_user_id=world["viewer"], reviewer_name="عمر")
        assert e.value.code == "approval_requires_reviewer"
        assert version_status(c, world["v1"]) == "pending_review"


def test_reviewer_from_another_tenant_is_rejected(world, admin):
    other = seed_tenant(admin, "وكالة ب")
    foreign_reviewer = seed_user(admin, other, is_reviewer=True)
    with tenant_conn(world["app_dsn"], world["tenant"]) as c:
        with pytest.raises(ApprovalError) as e:
            approve(world, c, reviewer_user_id=foreign_reviewer)
        assert e.value.code == "approval_requires_reviewer"


def test_approval_is_bound_to_version_and_timestamped(world):
    with tenant_conn(world["app_dsn"], world["tenant"]) as c:
        a = approve(world, c)
        assert a["artefact_version_id"] == world["v1"]
        assert a["reviewer_user_id"] == world["reviewer"]
        assert a["reviewer_name_snapshot"] == "سارة"
        assert a["decided_at"] is not None
        assert a["applied"] is False
        assert version_status(c, world["v1"]) == "approved"


def test_approval_of_v1_does_not_carry_to_v2(world, admin):
    with tenant_conn(world["app_dsn"], world["tenant"]) as c:
        approve(world, c)
    _, v2 = seed_artefact_version(admin, world["tenant"], world["run"],
                                  artefact_id=world["artefact"], version=2)
    with tenant_conn(world["app_dsn"], world["tenant"]) as c:
        assert version_status(c, world["v1"]) == "approved"
        assert version_status(c, v2) == "pending_review"


def test_failed_build_cannot_be_approved(world, admin):
    _, broken = seed_artefact_version(admin, world["tenant"], world["run"],
                                      artefact_id=world["artefact"], version=2, build_ok=False)
    with tenant_conn(world["app_dsn"], world["tenant"]) as c:
        with pytest.raises(ApprovalError) as e:
            approve(world, c, artefact_version_id=broken)
        assert e.value.code == "artefact_not_ready"


def test_applied_cannot_be_set_true_via_service_or_sql(world, admin):
    with tenant_conn(world["app_dsn"], world["tenant"]) as c:
        a = approve(world, c)
    # Even the admin (superuser, bypasses RLS) cannot flip it: it is a schema constraint.
    with pytest.raises(psycopg.Error):
        admin.execute("update approvals set applied = true, applied_at = now() where id = %s",
                      (a["id"],))
    with pytest.raises(psycopg.Error):
        admin.execute(
            "insert into approvals (tenant_id, artefact_version_id, decision, reviewer_user_id,"
            " reviewer_name_snapshot, applied) values (%s, %s, 'approve', %s, 'سارة', true)",
            (world["tenant"], world["v1"], world["reviewer"]),
        )
    assert admin.execute("select applied from approvals where id = %s",
                         (a["id"],)).fetchone()[0] is False
