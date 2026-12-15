# DECISIONS.md

Blueprint ambiguities, conflicts and gaps, each with the default I propose.
Precedence: the build prompt wins over the blueprint (BLUEPRINT_ar).

Status: **proposed** = waiting for your OK · **open** = I need an answer from you · **accepted** = you confirmed.

---

## A. Starting point

### D-001 · The kit is not available: build from the blueprint as the spec — proposed
`seo-pilot-kit.zip` was never in the session, so the rule "keep the kit's pipeline logic unchanged and wrap it as a library" cannot be applied literally.
**Default:** treat the blueprint as the spec and write the pipeline library (`seo_core`) from it. Its behaviour is locked by the guard tests, not by kit parity. If the kit turns up later, I diff its behaviour against `seo_core` stage by stage and adopt the kit's logic wherever they differ, unless that breaks a guard.
**Risk:** the numbers come from logic you have not yet validated on real sites. Mitigation: the Phase 2 demo runs on real sites, and every number links to its source row so you can check it.

### D-002 · Where the code lives — accepted
`seo-system/` at the root of `tet-academy`, branch `claude/dreamy-lamport-ir35mq`. The existing CRM is untouched.

---

## B. Data model (section 2)

### D-003 · `runs.cost_budget_usd` is used but never defined — proposed
Section 5.3 caps cost via `runs.cost_budget_usd` (default $0.60), but the `runs` DDL has no such column.
**Default:** add `cost_budget_usd numeric(10,4) not null default 0.60` to `runs`.

### D-004 · `prompt_versions` has no `tenant_id` — proposed
Non-negotiable 4 requires `tenant_id` on every table; the blueprint's `prompt_versions` lacks it, and `prompts.tenant_id` is nullable (null = shared).
**Default:** add a nullable `tenant_id` to `prompt_versions`, mirroring `prompts`. RLS policy: a tenant reads its own rows plus shared (`tenant_id is null`) rows, and writes only its own. Shared rows are written only by migrations/seed as the owner role.

### D-005 · `tenants` has no `tenant_id` column — proposed
**Default:** `tenants` is the one table keyed by `id`; its RLS policy is `id = current tenant`. The only table outside RLS is `schema_migrations` (migration bookkeeping). The guard test allowlists exactly these two names.

### D-006 · `runs.question_set_id` points to a table that does not exist — open
AI visibility questions (`GET /v1/runs/{id}/questions`) need a home, but the blueprint defines none.
**Default:** add `question_sets (id, tenant_id, client_id, name, questions jsonb, created_at)`, where `questions` is `[{"question_id","question_text","is_brand":bool}]`. Adding a table does not conflict with "do not trim tables".
**Question for you:** who writes the questions in v1 — you per client, or a fixed default set of about 5 questions × 3 engines (blueprint 9.3)?

### D-007 · Soft delete: `deleted_at` is required but missing from the DDL — proposed
Section 2 says every delete is logical via `deleted_at`, but no table has the column.
**Default:** add `deleted_at timestamptz` to `tenants, users, clients, sites, runs, artefacts`. Fact and evidence tables are never deleted per row; they go with their run.

### D-008 · Which changes write `audit_events` — proposed
"Every modification is logged" would put millions of rows on `pages`/`page_facts`.
**Default:** row-level triggers on the low-volume, high-stakes tables (`tenants, users, clients, sites, runs, artefacts, artefact_versions, approvals, prompts, prompt_versions`). High-volume fact tables are logged once per stage (`stage.done` with row counts). Semantic events (`run.created`, `stage.failed`, `approval.recorded`, `build.failed`) are written by the app with `actor_type`.

### D-009 · `run_stages` uniqueness vs idempotency key — proposed
The DDL has `unique (run_id, key)`, but section 3.5 says each stage is idempotent "by `(run_id, key, attempt)`".
**Default:** keep one `run_stages` row per `(run_id, key)` with an `attempt` counter, as the DDL says. Idempotency is achieved by stage outputs: every write is an upsert on a natural key (`pages (run_id, url)`, `ai_answers (run_id, question_id, engine, captured_at)`, …), so re-running an attempt overwrites instead of duplicating. Evidence keys embed the attempt number so logs never collide.

### D-010 · `approvals.applied` is locked in v1 at schema level — proposed
**Default:** `check (applied = false and applied_at is null and applied_by is null)`. No service code path can flip it, and neither can raw SQL as a superuser. Lifting the lock in v2+ is a deliberate, reviewed migration.

### D-011 · Approval status is derived, not stored — proposed
The blueprint has no status column. **Default:** a version's status is its latest approval decision (`approve → approved`, `reject → rejected`, `request_changes → changes_requested`), or `pending_review` if it has none. A new version has no approvals, so it starts at `pending_review` automatically and nothing can carry over.

### D-012 · Model pricing has no home — proposed
Cost must be computed per call, model IDs must live only in `prompt_versions`, and the blueprint gives prices nowhere.
**Default:** add `model_prices (model, input_per_mtok, output_per_mtok, cached_input_per_mtok, effective_from, tenant_id null)`, seeded by migration. A model call with no price row fails closed (`stage_failed`) rather than being logged at $0.

---

## C. Security and tenancy

### D-013 · How RLS is made real — proposed
- The app connects as a non-superuser, `NOBYPASSRLS` role. Migrations run as the owner role.
- `FORCE ROW LEVEL SECURITY` on every table, so even the owner is filtered outside migrations.
- The policy uses `current_setting('app.tenant_id', true)::uuid`. If unset it is null and matches nothing, so a forgotten middleware fails closed (zero rows) instead of open.
- `app.tenant_id` is set per transaction (`set_config(..., true)`), so a pooled connection cannot leak a tenant into the next request.

### D-014 · Authentication in v1 (screen 1 / login is out of scope) — open
Section 6 says the middleware sets `app.tenant_id` "after verifying the JWT", but v1 builds no login screen and RBAC is v2.
**Default:** HS256 JWT with `{tenant_id, user_id}`, issued by a CLI (`seo-admin issue-token --user <email>`, 12h expiry). The UI reads it from a dev sign-in field. The signing key comes from env (`JWT_SECRET`).
**Question for you:** is a CLI-issued token acceptable for v1, given that only your team uses it?

### D-015 · The reviewer identity comes from the token, never the request body — proposed
`POST /v1/approvals` takes `{artefact_version_id, decision, note}` plus the typed `reviewer_name`. `reviewer_user_id` is the authenticated user, which must have `is_reviewer = true` in the same tenant; otherwise `approval_requires_reviewer` (400). This stops anyone approving "as" someone else.

### D-016 · An approval needs a version that built cleanly — proposed
Approving a version with `build_ok = false` returns `artefact_not_ready`.

---

## D. Errors and the run state machine

### D-017 · `claims_invalid` vs `invalid_claims` — proposed
The prompt says `claims_invalid`; blueprint 5.5 says `invalid_claims`. **Default:** `claims_invalid`, since the prompt wins.

### D-018 · Error codes missing from the mandatory list — proposed
Blueprint 3.1 lists the mandatory codes, but the system also needs `budget_exceeded`, `claims_invalid`, `illegal_transition`, `idempotency_conflict`, `not_found` and `unauthorized`.
**Default:** add them. HTTP status per code:

| code | HTTP |
|---|---|
| `invalid_url`, `approval_requires_reviewer` | 400 |
| `unauthorized` | 401 |
| `not_found` | 404 |
| `run_already_active`, `illegal_transition`, `artefact_not_ready`, `idempotency_conflict` | 409 |
| `robots_disallow`, `claims_invalid`, `unbound_placeholder`, `evidence_missing` | 422 |
| `budget_exceeded`, `quota_exceeded` | 429 |
| `site_unreachable`, `stage_failed` | 502 |

`quota_exceeded` is reserved; quotas are v2.

### D-019 · Run state transition table — proposed
The diagram is ambiguous about where `canceled` and retry can start. **Default:**

| from \ to | measuring | awaiting_evidence | generating | ready_for_review | delivered | failed | canceled |
|---|---|---|---|---|---|---|---|
| queued | ✓ | | | | | ✓ | ✓ |
| measuring | | ✓ | | | | ✓ | ✓ |
| awaiting_evidence | | | ✓ | | | ✓ | ✓ |
| generating | | | | ✓ | | ✓ | ✓ |
| ready_for_review | | | ✓ (rebuild → new version) | | ✓ | | |
| failed | ✓ / ✓ / ✓ (retry the failed stage's phase) | | | | | | |
| delivered, canceled | terminal | | | | | | |

Every other transition returns 409 `illegal_transition`. Cancel from `ready_for_review`, `delivered` or `failed` returns 409 (the blueprint says "409 if finished").
`generating → ready_for_review` happens only after every artefact's latest version passed the `unbound_placeholder` check.

### D-020 · Retry policy: "3 retries" vs "attempt max 3" — proposed
The prompt says "3 retries with backoff"; the blueprint says "attempt max 3, backoff 30s / 2m / 10m". Three delays imply four tries.
**Default:** 1 initial attempt + 3 retries after 30 s, 2 min, 10 min. On the 4th failure: stage `failed`, run `failed`, with `error_code`.
Some errors are deterministic and get no retry: `robots_disallow`, `invalid_url`, bot protection, `budget_exceeded`, `unbound_placeholder`. Retrying cannot change them.

### D-021 · A retry endpoint for screen 5's "retry" button — proposed
Screen 5's error state shows a retry button, but section 3 lists no endpoint for it. **Default:** `POST /v1/runs/{id}/stages/{key}/retry`, allowed only while the run is `failed`. It resets that stage's attempts and re-enqueues it.

### D-022 · Delivery in v1 — proposed
`POST /v1/runs/{id}/deliver` supports `channel: "link"` only (email is v2). It requires the latest version of every artefact in the run to be `approved`, else `artefact_not_ready`. The link is a presigned URL valid for 5 minutes, per section 6.

---

## E. Pipeline behaviour

### D-023 · Crawler politeness and "not measured" — proposed
- An honest User-Agent naming the bot plus a contact URL, set via env. No spoofing, no rotating IPs.
- `robots.txt` is obeyed for that UA. A disallowed start URL gives `robots_disallow` (422) at `POST /v1/runs`, before anything is queued.
- `Content-Signal: search=no` is treated as a disallow.
- `delay_s` comes from `sites.crawl_policy`, and `Crawl-delay` is honoured when it is larger.
- Bot protection is a 403/429/503 carrying a challenge marker (`cf-mitigated`, a captcha form, a JS challenge page). On detection the crawler stops the whole domain, sets `pages.blocked_by_bot_protection = true` for the hit, and every number that depended on unfetched pages is written as `value_text = 'not_measured'`. The report renders it as «لم نقِس»; it never estimates.

### D-024 · What counts as a number (shared by the build check and the gateway) — proposed
- Number forms: Latin `0-9`, Arabic-Indic `٠-٩`, Extended Arabic-Indic `۰-۹`, decimal `.`/`٫`, thousands `,`/`٬`, percent `%`/`٪` on either side, and ranges (`8-35`, `8–35`, `بين 8 و35`, `من 8 إلى 35`), where every endpoint counts.
- Digits glued to Latin letters are identifiers, not numbers: `H1`, `h2`, `og:image`, `UTF-8`, `x2`.
- Years and dates are numbers, so they need backing. That gives the 5–10% false positives blueprint 9.4 predicts; we fix them with rules, never by relaxing the check.

### D-025 · Where the report builder looks for bare numbers — proposed
Report templates are HTML, and CSS is full of numbers (`font-size: 14px`).
**Default:** the "no bare number in the template" check scans the *rendered visible text nodes* only. It excludes tags, attributes, `<style>` and `<script>`, and the values just injected from `numbers` rows (which are tracked by position, not by value).

### D-026 · Placeholder syntax and digit style — proposed
- Placeholders are `{{num:<key>}}`. The builder resolves them first; the rest of the template is sandboxed Jinja2 with no arithmetic filters.
- Values render with Latin digits by default. `clients.glossary.digits = "arab"` switches to Arabic-Indic.
- Times are stored in UTC and shown in `clients.glossary.tz`, default `Asia/Riyadh`.

### D-027 · Numbers inside model-written artefacts — proposed
When a content brief or drafted section passes the claims check, every `numbers` key its claims referenced is copied as a new `numbers` row bound to that new `artefact_version_id`, with the original `source_table`/`source_id`/`method`. Each version therefore carries its own complete provenance.

### D-028 · Rendering budget — proposed
Per blueprint 9.1, render (Playwright) only pages flagged by server-side signals (low `words_server`, missing `<nav>`, SPA markers), capped at 20% of crawled pages. Resource bytes use CDP `Network.loadingFinished`; when unmeasurable, `bytes_note` says why.

### D-029 · `string_match_v1` scoring — proposed
- Arabic normalisation before matching: strip diacritics and tatweel; unify alef forms, ى→ي and ة→ه; casefold Latin.
- `brand_mentioned`: any `clients.brand_terms` matches.
- `brand_cited_domain`: `clients.brand_domain`, or a subdomain of it, appears among the answer's URLs.
- `domains_seen`: registrable domains of all URLs found. `answer_words`: whitespace token count.
- Deterministic. Results are reported as "mentioned in X of N answers", never as a rank (blueprint 9.3).

### D-030 · Where AI answers are captured in v1 — open
v1 scope includes human paste capture, but screen 6 (the capture screen) is **not** in the v1 screen list (2, 4, 5, 7, 8).
**Default:** a compact paste panel inside screen 5 (run screen), shown while the run is `awaiting_evidence`. It posts to `POST /v1/runs/{id}/answers` and shows "X of N captured".
**Question for you:** OK, or do you want to skip AI visibility in v1 runs and go straight to `generating`?

---

## F. Model layer

### D-031 · Model IDs — proposed
They live only in `prompt_versions.model`, seeded by migration: Sonnet-class (`claude-sonnet-5-5`) for `analysis`, `brief` and `section_draft`; Haiku-class (`claude-haiku-5-5`) for `extract_facts`. No model ID appears in code, env or config. A test greps the code for `claude-` IDs outside the seed migration.

### D-032 · Cost display before Build — proposed
Screen 5 shows the spend so far (sum of `model_calls.cost_usd` for the run), plus a ceiling estimate for the selected kinds (`max_tokens` × price for each active prompt version), against `cost_budget_usd`. The gateway refuses any call whose worst-case cost would pass the cap, returning `budget_exceeded`.

### D-033 · Provider keys — proposed
Per-tenant KMS-encrypted keys and screen 10 are v2. In v1 there is one `ANTHROPIC_API_KEY` from env, read only by the gateway process.

---

## G. Stack

### D-034 · Stack choices — proposed
- **API:** FastAPI + Pydantic v2.
- **Worker:** arq on Redis. It's Python-native and async, simpler than Celery for one queue.
- **DB access:** psycopg 3 with plain SQL, no ORM.
- **Migrations:** numbered plain-SQL `up`/`down` files with a ~60-line runner, so the RLS policies stay readable in review.
- **Crawler:** httpx + selectolax.
- **Renderer:** a separate Playwright/Chromium HTTP service.
- **Storage:** S3 API (MinIO locally).
- **Web:** Next.js, RTL.

### D-035 · Client limit — proposed
"Up to 3 clients" is a v1 scope statement, not a quota; quotas are v2. Nothing enforces it.

---

## H. Product direction (from the conversation, 2026-12-15)

### D-036 · The wider platform vision does not change v1 — proposed
You want the system to grow into a paid SaaS covering AI-written articles, backlinks, technical SEO fixes and CRO, where users take action. See `ROADMAP.md`. The v1 scope is unchanged, because v1 is the foundation every later feature needs:
- numbers with provenance
- human approval
- tenant isolation

Two direct conflicts with the blueprint are recorded there:
- **Backlinks:** the blueprint says do not build a backlink database. Backlink data would be bought from an API instead.
- **Auto-apply:** `applied` stays false in v1. Pushing changes to Salla, Zid or Shopify comes later and always behind an approval.
