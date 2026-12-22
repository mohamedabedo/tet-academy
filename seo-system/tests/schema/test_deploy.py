"""Phase 6: the compose stack keeps the non-negotiables (no secrets in files, least exposure)."""
from __future__ import annotations

import pathlib
import re

import pytest

yaml = pytest.importorskip("yaml")
ROOT = pathlib.Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]


def _env(svc: str) -> dict:
    return SERVICES[svc].get("environment") or {}


def test_all_v1_services_are_defined():
    assert {"api", "worker", "renderer", "postgres", "redis", "minio", "setup"} <= set(SERVICES)


def test_no_secret_values_in_compose_or_dockerfiles():
    text = (ROOT / "docker-compose.yml").read_text()
    for key in ("PASSWORD", "SECRET", "ACCESS_KEY", "API_KEY"):
        for m in re.finditer(rf"^\s*[A-Z_]*{key}[A-Z_]*:\s*(\S+)", text, re.M):
            assert m.group(1).startswith("${"), m.group(0)
    for f in (ROOT / "docker").glob("*.Dockerfile"):
        assert not re.search(r"(?i)(password|secret|api_key)\s*=", f.read_text()), f


def test_only_the_api_is_published_and_only_on_localhost():
    published = {s: v["ports"] for s, v in SERVICES.items() if v.get("ports")}
    assert list(published) == ["api"]
    assert all(p.startswith("127.0.0.1:") for p in published["api"])


def test_model_key_reaches_only_the_gateway_hosts():
    holders = {s for s in SERVICES if "ANTHROPIC_API_KEY" in _env(s)}
    assert holders == {"worker", "admin"}


def test_api_and_worker_use_the_unprivileged_role():
    for s in ("api", "worker"):
        env = _env(s)
        assert "MIGRATOR_DSN" not in env, s
        assert env["DATABASE_URL"].startswith("postgresql://seo_app:"), s


def test_roles_script_keeps_rls_bypass_off_for_the_app():
    sql = (ROOT / "docker" / "postgres-init" / "01-roles.sh").read_text()
    assert "create role seo_app login nobypassrls" in sql


def test_images_run_as_non_root():
    for f in ("app.Dockerfile", "renderer.Dockerfile"):
        assert re.search(r"^USER (?!root)\S+", (ROOT / "docker" / f).read_text(), re.M), f
