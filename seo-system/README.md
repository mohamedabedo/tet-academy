# seo-system: SEO / GEO / AEO platform (v1 in progress)

Built from `BLUEPRINT_ar` and the v1 build prompt. It lives in this folder and is independent of the TET Academy CRM at the repo root.

- `PLAN.md`: component map, layout, phases, guard tests
- `DECISIONS.md`: blueprint gaps and conflicts, with the decision taken for each
- `ROADMAP.md`: v1 → v2 → v3 SaaS direction

Status: **Phase 6 done**: the whole v1 stack (api, worker, renderer, postgres, redis, minio) starts with one command. It sits on top of the Arabic RTL screens (Phase 5), the model gateway (Phase 4), the HTTP API (Phase 3) and the pipeline (Phase 2). All guards are green. Real runs so far: sapfitwear.com (Shopify), salla.sa/baytaltmar.com (Salla) and qharft.zid.store (Zid).

## Run it (Docker, one command)

Needs Docker Desktop (Mac/Windows) or Docker Engine with the compose plugin (Linux).

```bash
./start.sh                                         # Mac / Linux
powershell -ExecutionPolicy Bypass -File start.ps1 # Windows
```

**First run:**
1. Asks for your name (shown on approvals), your email, and optionally a Claude API key. Everything stays in `.env` on your machine.
2. Writes `.env` with random passwords and secrets.
3. Builds and starts api, worker, renderer, postgres, redis and minio.
4. `setup` runs the migrations and creates the bucket.
5. Seeds the three stores.
6. Prints your sign-in link (`http://localhost:8000/app#token=…`).

**Later runs:** start the stack and print a fresh link.

**Admin CLI:**
```bash
docker compose run --rm admin python -m seo_worker.cli build --run-id <id> --inline
docker compose run --rm -T admin python -m seo_worker.cli paste-answer --run-id <id> --question q1 --engine chatgpt --file /dev/stdin < answer.txt
docker compose run --rm admin python -m seo_app.cli issue-token --email you@agency --link http://localhost:8000
docker compose down        # stop (data stays in volumes)
docker compose down -v     # stop and delete all data
```

**Model key:**
- To add or change it later, edit `ANTHROPIC_API_KEY` in `.env`, then run `docker compose up -d worker`.
- Only the worker (and the admin CLI) receive it.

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

## Screens (Phase 5, blueprint 4)

Open `http://localhost:8000/app` with a sign-in link:

```bash
python -m seo_app.cli issue-token --email reviewer@agency.test --link http://localhost:8000
```

| Hash | Screen |
|---|---|
| `#/clients` | 2: clients, their sites and last run |
| `#/runs/new` | 4: start a run (existing site or a new URL) |
| `#/runs/{id}` | 5: stage timeline, AI answers count, cost panel and Build, artefacts, delivery |
| `#/artefacts/{id}[/v/{n}]` | 7 and 8: sandboxed report, the source of each number, and the approval gate |

The UI is three static files (`web/`) with no build step (D-074). Screen tests: `node --test web/tests/*.test.mjs` (Playwright from `renderer/node_modules`).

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
| GET | `/v1/runs/{id}/cost-estimate` | `?kinds=` spend so far + ceiling vs budget (before Build) |
| POST | `/v1/runs/{id}/build` | `{kinds?}` → 202, builds new artefact versions; 429 `budget_exceeded` if the ceiling passes the budget |
| POST | `/v1/runs/{id}/model-outputs` | `{kind: "content_brief", text, prompt_version_id}` → 201, the reviewer's edit as a new pending version (numbers only as `{{num:key}}`) |
| GET | `/v1/artefacts/{id}/versions` | versions, status, approvals |
| GET | `/v1/artefacts/{id}/versions/{v}/body` | the report (`?format=html`) |
| GET | `/v1/artefacts/{id}/versions/{v}/numbers` | every number with its source |
| POST | `/v1/approvals` | `{artefact_version_id, decision, reviewer_name, note?}` |
| POST | `/v1/runs/{id}/deliver` | `{channel: "link"}`, only when every artefact is approved |

## Model gateway (Phase 4, blueprint 5)

The pipeline reaches a model only through `seo_gateway.Gateway.call()`. The only module that imports the Anthropic SDK is `seo_gateway/anthropic_provider.py`.

- **Prompts:** rows in `prompt_versions` (seed migration 0002), never files. Each row holds the model ID, `max_tokens`, effort and output JSON Schema. Active versions are frozen by a trigger.
- **Steps in v1:**
  - `analysis` (Sonnet-class): the analytical reading inside the technical audit.
  - `extract_facts` (Haiku-class): the store's topics.
  - `brief` (Sonnet-class): the `content_brief` artefact.
- **Numbers:** every number the model writes must equal a measured value whose key its claim references. Otherwise `claims_invalid`: one retry with feedback, then the stage fails closed. Accepted numbers are injected into the report from the numbers table with their provenance.
- **Cost:** every attempt is logged in `model_calls` with its tokens, cost and latency. A call whose worst case would pass `runs.cost_budget_usd` ($0.60 by default) is refused with `budget_exceeded` before it is sent.
- **No key:** with `ANTHROPIC_API_KEY` empty, the model steps are recorded as skipped (`provider_not_configured`) and the measured reports still build.

```
ANTHROPIC_API_KEY=... .venv/bin/python -m seo_worker.cli build --run-id <run> --inline   # live build + model calls
.venv/bin/python -m seo_worker.cli show --run-id <run>                                    # stages + model_calls with cost
```
