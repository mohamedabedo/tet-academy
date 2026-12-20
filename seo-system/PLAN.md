# PLAN.md — v1 build plan (Phase 0)

Spec: `BLUEPRINT_ar` (sections 0–11). The build prompt wins over the blueprint where they differ.
Open questions and defaults: `DECISIONS.md`. Product direction beyond v1: `ROADMAP.md`.

## 1. The kit → new components (blueprint section 10)

The kit itself is not available (D-001), so the "kit artefact" column below is the
kit file the blueprint names. Each one is rebuilt behind the same contract in
`seo_core`, a pure library with no DB, no network config and no LLM. Workers
call that library and persist its output.

| Kit artefact (per blueprint) | What it did | New home | State moves to |
|---|---|---|---|
| `runs/<id>/run.json` | run + stage status | `seo_worker.stages` + `seo_core.run_state` (transition table) | `runs`, `run_stages` |
| crawler in `scripts/` | robots, sitemap, fetch HTML | `seo_core.crawl` | `pages`; raw HTML → object storage, `evidence_blobs` |
| `runs/<id>/data/audit.json` (catalogue) | per-page SEO facts | `seo_core.catalog` | `pages` + `page_facts` (rows, not a JSON blob) |
| `render_gap.py` | server HTML vs rendered DOM | `seo_core.render_gap` + `renderer/` service | `render_gaps` |
| `runs/<id>/evidence/answers/*.json` | pasted AI answers | `seo_core.aivis` (`string_match_v1`) | `ai_answers` + `evidence_blobs` |
| `out/numbers_provenance.json` | number → source | `seo_core.report.collect_numbers` | `numbers` |
| `build_report.py` (fail-closed) | template + numbers → report | `seo_core.report.build_report` (same logic, reads `numbers` rows) | `artefacts`, `artefact_versions` |
| `approvals/approval_log.json` | who approved what | `seo_app.approvals` | `approvals` + `audit_events` |
| `prompts/*.md` | prompt texts | seed migration | `prompts`, `prompt_versions` |
| `templates/` | report templates | `seo_core/templates/` (no literal numbers allowed) | — |
| `app/server.py` (`python3 app/server.py`) | local UI/server | `seo_app` (FastAPI) + `web/` (static ES module, D-074) | — |

New components with no kit equivalent:
- `seo_gateway`: the model gateway (versioned prompts, JSON schema, claims check, budget, `model_calls`).
- `seo_db`: migrations and the runner.
- `deploy/`: docker compose.

## 2. Repository layout

```
seo-system/
  seo_core/        pure pipeline library: crawl, catalog, render_gap, aivis, report,
                   numerals (number extraction), run_state (transition table)
  seo_db/          migrations/NNNN_*.up.sql / .down.sql, migrate.py
  seo_gateway/     gateway.py, claims.py, prompts.py, pricing.py
  seo_worker/      arq settings, stage runner (idempotent, retry/backoff)
  seo_app/         FastAPI: db.connect (tenant scoping), errors (RFC 7807),
                   idempotency, approvals, routes
  renderer/        Playwright service: /render, /pdf
  web/             static RTL UI (no build step): screens 2, 4, 5, 7, 8
  deploy/          docker-compose.yml, Dockerfiles
  tests/guards/    guard tests: never edited to pass (checksummed)
  tests/…          phase tests
  .env.example
```

Dependency rule: `seo_core` imports nothing from the others. Only `seo_gateway` may import an LLM SDK. A guard test enforces this for `seo_core` and `seo_worker`.

## 3. Guard tests (written first, run at every phase)

| File | Covers | Cases |
|---|---|---|
| `test_provenance_guard.py` | unbound placeholder; row without provenance; bare number in template (Latin, Arabic-Indic, %); number extraction (Latin, `٠-٩`, `۰-۹`, `٫ ٬ ٪`, «بين 8 و35», «من 8 إلى 35»); claims check; one retry then fail closed; no LLM SDK in `seo_core`/`seo_worker` | 37 |
| `test_approval_gate.py` | no typed name; no reviewer; non-reviewer; reviewer of another tenant; approval bound to a version and timestamped; v1 approval does not carry to v2; failed build cannot be approved; `applied` cannot become true, even via raw SQL as superuser | 10 |
| `test_tenant_isolation.py` | `tenant_id` on every table; RLS enabled and forced on every table; app role not privileged; A cannot read B in any table; A cannot write B rows; no tenant set → nothing | 6 |

They run against a real Postgres 16 as a non-superuser role, because RLS means nothing for a superuser.
`tests/guards/GUARDS.sha256` pins their contents, and `scripts/check_guards.sh` fails if any guard file changes. The check runs before every test run.

Run:
```
SEO_TEST_ADMIN_DSN=postgresql://postgres@localhost:5433/postgres .venv/bin/pytest tests/guards
```

Total: 53 cases.

## 4. Phases and how each is verified

| Phase | Builds | Done when |
|---|---|---|
| 1 | All section 2 tables (none trimmed) + D-003…D-012 additions; RLS + forced; up/down migrations; seed (prompts, prices) | tenant-isolation and approval guards green; `up → down → up` round-trip test |
| 2 | `seo_core` + worker: crawl → catalog → render → aivis scoring → report build writing `numbers`; idempotent stages; 1+3 tries with backoff; transition table (illegal → 409) | provenance guard green; stage re-run produces no duplicates; demo on a real public site |
| 3 | API per section 3; RFC 7807 with the mandatory codes; Idempotency-Key on creating POSTs; SSE events | contract tests per endpoint and error code; replayed POST returns the same resource |
| 4 | Gateway: prompt versions, JSON-schema output, claims check, `model_calls`, $0.60 cap → `budget_exceeded` | gateway tests with a fake provider; one live brief on a real run |
| 5 | Screens 2, 4, 5, 7, 8; RTL Arabic; empty/loading/error/done each; approve disabled without a typed name; cost before Build | Playwright tests for every screen × state |
| 6 | docker compose: api, worker, renderer, postgres, redis, minio; `docker compose up` | clean machine → one command → full run |

v1 is done when there's a full run on 3 real sites, zero numbers without provenance, a human approval on every artefact, and the section 11 checklist passes.

## 5. Out of scope for v1 (not built)

RBAC, quotas, scheduling, engine APIs, eval-suite automation, login screen (screen 1), screens 3, 6, 9 and 10, email delivery, per-tenant KMS keys, auto-apply.
See `ROADMAP.md` for when each arrives.
