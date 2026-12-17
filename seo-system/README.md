# seo-system: SEO / GEO / AEO platform (v1 in progress)

Built from `BLUEPRINT_ar` and the v1 build prompt. It lives in this folder and is independent of the TET Academy CRM at the repo root.

- `PLAN.md`: component map, layout, phases, guard tests
- `DECISIONS.md`: blueprint gaps and conflicts, with the decision taken for each
- `ROADMAP.md`: v1 → v2 → v3 SaaS direction

Status: **Phase 3 done**. The pipeline library, worker (arq), renderer and report builder (Phase 2) are now driven by the HTTP API (Phase 3). All guards are green. Real runs so far: sapfitwear.com (Shopify), salla.sa/baytaltmar.com (Salla) and qharft.zid.store (Zid).

## Setup and tests

```
python3 -m venv .venv && .venv/bin/pip install -e ".[test]"
cp .env.example .env            # fill in; never commit .env
scripts/check_guards.sh         # guard files unchanged?
SEO_TEST_ADMIN_DSN=postgresql://postgres@localhost:5433/postgres .venv/bin/pytest tests
```

Migrations run as the migrator role, never the app role:
```
.venv/bin/python -m seo_db.migrate up   --dsn "$MIGRATOR_DSN" --app-role seo_app
.venv/bin/python -m seo_db.migrate down --dsn "$MIGRATOR_DSN" --app-role seo_app
```

## Running it

Each process reads its configuration from the environment (`.env.example` lists every variable):
```
node renderer/server.js                                  # renderer, :3100
.venv/bin/arq seo_worker.arq_app.WorkerSettings          # worker
.venv/bin/python -m seo_app                              # API, :8000 (docs at /docs)
.venv/bin/python -m seo_app.cli issue-token --email reviewer@agency.test   # v1 access token
```

## API v1 (blueprint section 3)

Every request needs `Authorization: Bearer <token>`. Errors are RFC 7807 (`application/problem+json`) with a `code`. POSTs that create something need an `Idempotency-Key`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/v1/me` | signed-in user, `is_reviewer` |
| GET | `/v1/clients` | clients, their sites, latest run (screen 2) |
| POST | `/v1/runs` | `{site_id}` or `{url, client_id}` → 202 `{run_id, status, poll_url}` |
| GET | `/v1/runs` | `?client_id&status&cursor&limit` |
| GET | `/v1/runs/{id}` | run, stages, artefacts, cost, evidence count, allowed actions |
| GET | `/v1/runs/{id}/events` | SSE: `run`, `stage`, `end` |
| POST | `/v1/runs/{id}/cancel` | 409 `illegal_transition` once finished |
| POST | `/v1/runs/{id}/resume` | re-enqueue a run whose job was lost |
| POST | `/v1/runs/{id}/stages/{key}/retry` | retry the failed stage of a failed run |
| GET | `/v1/runs/{id}/questions` | AI-visibility questions × engines, captured or not |
| POST | `/v1/runs/{id}/answers` | paste an engine answer → scored at once |
| POST | `/v1/runs/{id}/answers/{answer_id}/rescore` | score again with the current brand terms |
| POST | `/v1/runs/{id}/build` | `{kinds?}` → 202, builds new artefact versions |
| GET | `/v1/artefacts/{id}/versions` | versions, status, approvals |
| GET | `/v1/artefacts/{id}/versions/{v}/body` | the report (`?format=html`) |
| GET | `/v1/artefacts/{id}/versions/{v}/numbers` | every number with its source |
| POST | `/v1/approvals` | `{artefact_version_id, decision, reviewer_name, note?}` |
| POST | `/v1/runs/{id}/deliver` | `{channel: "link"}`, only when every artefact is approved |

`POST /v1/runs/{id}/model-outputs` arrives with the model gateway (Phase 4).
