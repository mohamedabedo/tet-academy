# seo-system: SEO / GEO / AEO platform (v1 in progress)

Built from `BLUEPRINT_ar` and the v1 build prompt. It lives in this folder and is independent of the TET Academy CRM at the repo root.

- `PLAN.md`: component map, layout, phases, guard tests
- `DECISIONS.md`: blueprint gaps and conflicts, with proposed defaults (some need your answer)
- `ROADMAP.md`: v1 → v2 → v3 SaaS direction

Status: **Phase 0 done**. Guard tests are written and pinned, and red until Phase 1 and 2 provide the code under test.

```
python3 -m venv .venv && .venv/bin/pip install pytest "psycopg[binary]"
scripts/check_guards.sh
SEO_TEST_ADMIN_DSN=postgresql://postgres@localhost:5433/postgres .venv/bin/pytest tests/guards
```
