"""The v1 UI (screens 2, 4, 5, 7, 8) is three static files served by the API with a strict CSP.
Screen behaviour is tested in web/tests/ (Playwright); these check how the files are served."""
from __future__ import annotations


def test_ui_is_public_rtl_and_locked_down(world):
    r = world["client"].get("/app")
    assert r.status_code == 200
    assert 'dir="rtl"' in r.text and 'lang="ar"' in r.text
    csp = r.headers["content-security-policy"]
    for rule in ("default-src 'self'", "script-src 'self'", "frame-ancestors 'none'", "object-src 'none'"):
        assert rule in csp
    assert "unsafe-eval" not in csp and "script-src 'self' 'unsafe-inline'" not in csp
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"


def test_ui_assets_and_nothing_else(world):
    c = world["client"]
    js = c.get("/app/assets/app.js")
    assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
    assert c.get("/app/assets/styles.css").headers["content-type"].startswith("text/css")
    for name in ("index.html", "..%2Fseo_app%2Fapi.py", "tests", ".env"):
        assert c.get(f"/app/assets/{name}").status_code == 404


def test_root_redirects_to_ui_and_api_stays_protected(world):
    c = world["client"]
    r = c.get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/app"
    assert c.get("/v1/clients").status_code == 401
    assert c.get("/application").status_code == 401  # only /app and /app/... are public


def test_ui_never_builds_html_from_strings():
    """Text from the API or crawled sites must reach the DOM as text nodes only."""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[2] / "web" / "app.js").read_text()
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert sink not in src, sink
