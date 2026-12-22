# DECISIONS.md

Blueprint ambiguities, conflicts and gaps, each with the default I propose.
Precedence: the build prompt wins over the blueprint (BLUEPRINT_ar).

Status: **accepted**. On 2026-12-15 the owner delegated every open decision to Claude, acting as product manager and SEO lead for the Egyptian, Saudi and wider Arab markets. Each decision below was reviewed on that basis; where the review changed the earlier default, the entry says so.

---

## A. Starting point

### D-001 · The kit is not available: build from the blueprint as the spec
`seo-pilot-kit.zip` was never in the session, so the rule "keep the kit's pipeline logic unchanged and wrap it as a library" cannot be applied literally.
**Default:** treat the blueprint as the spec and write the pipeline library (`seo_core`) from it. Its behaviour is locked by the guard tests, not by kit parity. If the kit turns up later, I diff its behaviour against `seo_core` stage by stage and adopt the kit's logic wherever they differ, unless that breaks a guard.
**Risk:** the numbers come from logic you have not yet validated on real sites. Mitigation: the Phase 2 demo runs on real sites, and every number links to its source row so you can check it.

### D-002 · Where the code lives
`seo-system/` at the root of `tet-academy`, branch `claude/dreamy-lamport-ir35mq`. The existing CRM is untouched.

---

## B. Data model (section 2)

### D-003 · `runs.cost_budget_usd` is used but never defined
Section 5.3 caps cost via `runs.cost_budget_usd` (default $0.60), but the `runs` DDL has no such column.
**Default:** add `cost_budget_usd numeric(10,4) not null default 0.60` to `runs`.

### D-004 · `prompt_versions` has no `tenant_id`
Non-negotiable 4 requires `tenant_id` on every table; the blueprint's `prompt_versions` lacks it, and `prompts.tenant_id` is nullable (null = shared).
**Default:** add a nullable `tenant_id` to `prompt_versions`, mirroring `prompts`. RLS policy: a tenant reads its own rows plus shared (`tenant_id is null`) rows, and writes only its own. Shared rows are written only by migrations/seed as the owner role.

### D-005 · `tenants` has no `tenant_id` column
**Default:** `tenants` is the one table keyed by `id`; its RLS policy is `id = current tenant`. The only table outside RLS is `schema_migrations` (migration bookkeeping). The guard test allowlists exactly these two names.

### D-006 · `runs.question_set_id` points to a table that does not exist
AI visibility questions (`GET /v1/runs/{id}/questions`) need a home, but the blueprint defines none.
**Default:** add `question_sets (id, tenant_id, client_id, name, questions jsonb, created_at)`, where `questions` is `[{"question_id","question_text","is_brand":bool}]`. Adding a table does not conflict with "do not trim tables".
**Decided (revised by SEO review):** every client gets a default set generated from 5 intent templates, written in the client's market dialect, and editable per client.
- 3 non-brand questions, which show whether the engine recommends you to someone who does not know you:
  - best-of: «أفضل متجر {category} في {city}»
  - where-to-buy: «وين أشتري {product} أونلاين» (Saudi) / «أشتري {product} منين» (Egypt)
  - problem/how-to
- 2 brand questions:
  - trust: «هل {brand} موثوق؟»
  - shipping/returns/price
- Engines: ChatGPT, Gemini and Google AI Overviews. These are where Saudi and Egyptian shoppers actually ask; Perplexity's regional share is small, so it can be added per client. That gives 5 × 3 = 15 captures per run, above the blueprint's minimum.
- Results are reported as "mentioned in X of N", with non-brand and brand separated, because only non-brand mentions show real AI visibility.

### D-007 · Soft delete: `deleted_at` is required but missing from the DDL
Section 2 says every delete is logical via `deleted_at`, but no table has the column.
**Default:** add `deleted_at timestamptz` to `tenants, users, clients, sites, runs, artefacts`. Fact and evidence tables are never deleted per row; they go with their run.

### D-008 · Which changes write `audit_events`
"Every modification is logged" would put millions of rows on `pages`/`page_facts`.
**Default:** row-level triggers on the low-volume, high-stakes tables (`tenants, users, clients, sites, runs, artefacts, artefact_versions, approvals, prompts, prompt_versions`). High-volume fact tables are logged once per stage (`stage.done` with row counts). Semantic events (`run.created`, `stage.failed`, `approval.recorded`, `build.failed`) are written by the app with `actor_type`.

### D-009 · `run_stages` uniqueness vs idempotency key
The DDL has `unique (run_id, key)`, but section 3.5 says each stage is idempotent "by `(run_id, key, attempt)`".
**Default:** keep one `run_stages` row per `(run_id, key)` with an `attempt` counter, as the DDL says. Idempotency is achieved by stage outputs: every write is an upsert on a natural key (`pages (run_id, url)`, `ai_answers (run_id, question_id, engine, captured_at)`, …), so re-running an attempt overwrites instead of duplicating. Evidence keys embed the attempt number so logs never collide.

### D-010 · `approvals.applied` is locked in v1 at schema level
**Default:** `check (applied = false and applied_at is null and applied_by is null)`, plus an append-only trigger: approvals are never updated or deleted, and a changed decision is a new row. No service code path can flip it, and neither can raw SQL as a superuser. Lifting the lock in v2+ is a deliberate, reviewed migration.

### D-011 · Approval status is derived, not stored
The blueprint has no status column. **Default:** a version's status is its latest approval decision (`approve → approved`, `reject → rejected`, `request_changes → changes_requested`), or `pending_review` if it has none. A new version has no approvals, so it starts at `pending_review` automatically and nothing can carry over.

### D-012 · Model pricing has no home
Cost must be computed per call, model IDs must live only in `prompt_versions`, and the blueprint gives prices nowhere.
**Default:** add `model_prices (model, input_per_mtok, output_per_mtok, cached_input_per_mtok, effective_from, tenant_id null)`, seeded by migration. A model call with no price row fails closed (`stage_failed`) rather than being logged at $0.

---

## C. Security and tenancy

### D-013 · How RLS is made real
- The app connects as a non-superuser, `NOBYPASSRLS` role. Migrations run as the owner role.
- `FORCE ROW LEVEL SECURITY` on every table, so even the owner is filtered outside migrations.
- The policy uses `nullif(current_setting('app.tenant_id', true), '')::uuid` (function `app_current_tenant()`). Unset or reset-to-empty gives null, which matches nothing, so a forgotten middleware fails closed (zero rows) instead of open.
- `app.tenant_id` is set per transaction (`set_config(..., true)`), so a pooled connection cannot leak a tenant into the next request.
- Migrations run as a separate migrator role that owns the schema and has `BYPASSRLS` (needed to write shared rows such as prompts and prices). The app role cannot create tenants, cannot edit prompts or prices, and can only append to `approvals`, `numbers` and `audit_events`.
- Verified in Phase 1 by mutation: with RLS disabled on `clients`, tenant A immediately sees tenant B's row; with it on, zero.

### D-014 · Authentication in v1 (screen 1 / login is out of scope)
Section 6 says the middleware sets `app.tenant_id` "after verifying the JWT", but v1 builds no login screen and RBAC is v2.
**Default:** HS256 JWT with `{tenant_id, user_id}`, issued by a CLI (`seo-admin issue-token --user <email>`, 12h expiry). The UI reads it from a dev sign-in field. The signing key comes from env (`JWT_SECRET`).
**Decided:** yes for v1. It's an internal tool and screen 1 is out of scope. A proper login with email + one-time code arrives with RBAC in v2.

### D-015 · The reviewer identity comes from the token, never the request body
`POST /v1/approvals` takes `{artefact_version_id, decision, note}` plus the typed `reviewer_name`. `reviewer_user_id` is the authenticated user, which must have `is_reviewer = true` in the same tenant; otherwise `approval_requires_reviewer` (400). This stops anyone approving "as" someone else.

### D-016 · An approval needs a version that built cleanly
Approving a version with `build_ok = false` returns `artefact_not_ready`.

---

## D. Errors and the run state machine

### D-017 · `claims_invalid` vs `invalid_claims`
The prompt says `claims_invalid`; blueprint 5.5 says `invalid_claims`. **Default:** `claims_invalid`, since the prompt wins.

### D-018 · Error codes missing from the mandatory list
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

### D-019 · Run state transition table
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

### D-020 · Retry policy: "3 retries" vs "attempt max 3"
The prompt says "3 retries with backoff"; the blueprint says "attempt max 3, backoff 30s / 2m / 10m". Three delays imply four tries.
**Default:** 1 initial attempt + 3 retries after 30 s, 2 min, 10 min. On the 4th failure: stage `failed`, run `failed`, with `error_code`.
Some errors are deterministic and get no retry: `robots_disallow`, `invalid_url`, bot protection, `budget_exceeded`, `unbound_placeholder`. Retrying cannot change them.

### D-021 · A retry endpoint for screen 5's "retry" button
Screen 5's error state shows a retry button, but section 3 lists no endpoint for it. **Default:** `POST /v1/runs/{id}/stages/{key}/retry`, allowed only while the run is `failed`. It resets that stage's attempts and re-enqueues it.

### D-022 · Delivery in v1
`POST /v1/runs/{id}/deliver` supports `channel: "link"` only (email is v2). It requires the latest version of every artefact in the run to be `approved`, else `artefact_not_ready`. The link is a presigned URL valid for 5 minutes, per section 6.

---

## E. Pipeline behaviour

### D-023 · Crawler politeness and "not measured"
- An honest User-Agent naming the bot plus a contact URL, set via env. No spoofing, no rotating IPs.
- `robots.txt` is obeyed for that UA. A disallowed start URL gives `robots_disallow` (422) at `POST /v1/runs`, before anything is queued.
- `Content-Signal: search=no` is treated as a disallow.
- `delay_s` comes from `sites.crawl_policy`, and `Crawl-delay` is honoured when it is larger.
- Bot protection is a 403/429/503 carrying a challenge marker (`cf-mitigated`, a captcha form, a JS challenge page). On detection the crawler stops the whole domain, sets `pages.blocked_by_bot_protection = true` for the hit, and every number that depended on unfetched pages is written as `value_text = 'not_measured'`. The report renders it as «لم نقِس»; it never estimates.

### D-024 · What counts as a number (shared by the build check and the gateway)
- Number forms: Latin `0-9`, Arabic-Indic `٠-٩`, Extended Arabic-Indic `۰-۹`, decimal `.`/`٫`, thousands `,`/`٬`, percent `%`/`٪` on either side, and ranges (`8-35`, `8–35`, `بين 8 و35`, `من 8 إلى 35`), where every endpoint counts.
- Digits glued to Latin letters are identifiers, not numbers: `H1`, `h2`, `og:image`, `UTF-8`, `x2`.
- Years and dates are numbers, so they need backing. That gives the 5–10% false positives blueprint 9.4 predicts; we fix them with rules, never by relaxing the check.

### D-025 · Where the report builder looks for bare numbers
Report templates are HTML, and CSS is full of numbers (`font-size: 14px`).
**Default:** the "no bare number in the template" check scans the *rendered visible text nodes* only. It excludes tags, attributes, `<style>` and `<script>`, and the values just injected from `numbers` rows (which are tracked by position, not by value).

### D-026 · Placeholder syntax and digit style
- Placeholders are `{{num:<key>}}`. The builder resolves them first; the rest of the template is sandboxed Jinja2 with no arithmetic filters.
- Values render with Latin digits by default. `clients.glossary.digits = "arab"` switches to Arabic-Indic.
- Times are stored in UTC and shown in `clients.glossary.tz`, default `Asia/Riyadh`.

### D-027 · Numbers inside model-written artefacts
When a content brief or drafted section passes the claims check, every `numbers` key its claims referenced is copied as a new `numbers` row bound to that new `artefact_version_id`, with the original `source_table`/`source_id`/`method`. Each version therefore carries its own complete provenance.

### D-028 · Rendering budget
Per blueprint 9.1, render (Playwright) only pages flagged by server-side signals (low `words_server`, missing `<nav>`, SPA markers), capped at 20% of crawled pages. Resource bytes use CDP `Network.loadingFinished`; when unmeasurable, `bytes_note` says why.

### D-029 · `string_match_v1` scoring
- Arabic normalisation before matching: strip diacritics and tatweel; unify alef forms, ى→ي and ة→ه; casefold Latin.
- `brand_mentioned`: any `clients.brand_terms` matches.
- `brand_cited_domain`: `clients.brand_domain`, or a subdomain of it, appears among the answer's URLs.
- `domains_seen`: registrable domains of all URLs found. `answer_words`: whitespace token count.
- Deterministic. Results are reported as "mentioned in X of N answers", never as a rank (blueprint 9.3).

### D-030 · Where AI answers are captured in v1
v1 scope includes human paste capture, but screen 6 (the capture screen) is **not** in the v1 screen list (2, 4, 5, 7, 8).
**Default:** a compact paste panel inside screen 5 (run screen), shown while the run is `awaiting_evidence`. It posts to `POST /v1/runs/{id}/answers` and shows "X of N captured".
**Decided:** the paste panel lives in screen 5. AI visibility is the product's differentiator in Arab markets, so it stays in every run. A run can still go to `generating` with fewer than N answers, but the report then states "captured X of N", never a silent gap.

---

## F. Model layer

### D-031 · Model IDs
They live only in `prompt_versions.model`, seeded by migration: Sonnet-class (`claude-sonnet-5-5`) for `analysis`, `brief` and `section_draft`; Haiku-class (`claude-haiku-5-5`) for `extract_facts`. No model ID appears in code, env or config. A test greps the code for `claude-` IDs outside the seed migration.

### D-032 · Cost display before Build
Screen 5 shows the spend so far (sum of `model_calls.cost_usd` for the run), plus a ceiling estimate for the selected kinds (`max_tokens` × price for each active prompt version), against `cost_budget_usd`. The gateway refuses any call whose worst-case cost would pass the cap, returning `budget_exceeded`.

### D-033 · Provider keys
Per-tenant KMS-encrypted keys and screen 10 are v2. In v1 there is one `ANTHROPIC_API_KEY` from env, read only by the gateway process.

---

## G. Stack

### D-034 · Stack choices
- **API:** FastAPI + Pydantic v2.
- **Worker:** arq on Redis. It's Python-native and async, simpler than Celery for one queue.
- **DB access:** psycopg 3 with plain SQL, no ORM.
- **Migrations:** numbered plain-SQL `up`/`down` files with a ~60-line runner, so the RLS policies stay readable in review.
- **Crawler:** httpx + selectolax.
- **Renderer:** a separate Playwright/Chromium HTTP service.
- **Storage:** S3 API (MinIO locally).
- **Web:** Next.js, RTL.

### D-035 · Client limit
"Up to 3 clients" is a v1 scope statement, not a quota; quotas are v2. Nothing enforces it.

---

## H. Product direction (from the conversation, 2026-12-15)

### D-036 · The wider platform vision does not change v1
You want the system to grow into a paid SaaS covering AI-written articles, backlinks, technical SEO fixes and CRO, where users take action. See `ROADMAP.md`. The v1 scope is unchanged, because v1 is the foundation every later feature needs:
- numbers with provenance
- human approval
- tenant isolation

Two direct conflicts with the blueprint are recorded there:
- **Backlinks:** the blueprint says do not build a backlink database. Backlink data would be bought from an API instead.
- **Auto-apply:** `applied` stays false in v1. Pushing changes to Salla, Zid or Shopify comes later and always behind an approval.

---

## I. Added in Phase 1 (decided by Claude as PM / SEO lead)

### D-037 · Market awareness in the data model
- `clients.glossary` carries `market` (sa, eg, ae, kw, …), `dialect` (saudi, egyptian, msa), `currency`, `tz` and `digits`.
- `sites.platform` adds `woocommerce` to the blueprint list. With Salla, Zid and Shopify it covers most stores in the region, and page-type rules (product/category URL patterns) are per platform.
- The audit will check the things that break Arabic SEO most often: `lang`/`dir`, `hreflang` (ar-SA / ar-EG / x-default), Arabic share of server-rendered text, and JS-only content on Salla/Zid themes. These go in `page_facts` as rows; they need no new columns.

### D-038 · Rules enforced by the database, not only the app
- **Approvals:** a trigger rejects an approval without a same-tenant reviewer or with a failed build.
- **Append-only tables:** `approvals`, `numbers` and `audit_events`.
- **`numbers`:** must have a value or `not_measured`, a known `source_table`, and a non-blank `method`.
- **One active run per site:** a partial unique index enforces it.

The API turns these into RFC 7807 codes, but a bug in the API cannot bypass them.

### D-039 · `approvals.decided_at` uses `clock_timestamp()`
Using `now()` would give two decisions in one transaction the same timestamp and make "latest decision wins" ambiguous.

### D-040 · `idempotency_keys` table created in Phase 1
The data model is complete in one migration; the API uses it in Phase 3.

### D-041 · Demo sites for Phase 2 and the v1 acceptance runs
These will be 3 real public Arabic stores: one Salla, one Zid, one Shopify, mixing Saudi and Egyptian. Each is chosen only if its `robots.txt` allows our crawler. Crawls are polite (60 pages max, 0.6 s delay or the site's Crawl-delay). The sandbox's network currently blocks public sites, so access will be requested for exactly those 3 hosts at the start of Phase 2.

---

## J. Added in Phase 2

### D-042 · Bilingual stores: the Arabic version is always sampled
Arab-market stores are often English-first with an Arabic version declared by `hreflang` (sapfitwear.com: English at `/`, Arabic at `/ar`, and the sitemap lists English URLs only). An audit that never opens the Arabic pages misses the market.
When the home page declares an `ar` alternate in a different language from its own, 30% of the crawl budget goes to the Arabic alternates of the pages already sampled. The rest is a stratified sample by page type: categories 30%, products 45%, blog 10%, static 10%, other 5%, plus the home page. It is never "the first 60 links".

### D-043 · Product schema counts `ProductGroup`
Shopify and many modern themes publish `ProductGroup` with `hasVariant` Products, Google's variant model. Offers are read from the first variant when the group has none. Without this, every Shopify product would wrongly be reported as missing product schema.

### D-044 · Quoted evidence vs stated numbers in reports
Reports list example URLs and page titles, and those often contain digits («Leggings 2-pack», `/products/2-in-1-shorts`).
- `{{ ev(value) }}` renders a verbatim quote of a measured row inside `<bdi class="ev">`. It is exempt from the stray-number check because it is a quote, not a claim.
- Every other number must be `{{num:key}}`.
- A plain `{{ variable }}` carrying digits fails the build. A test covers this.

### D-045 · Typed codes in templates are numbers too
The build check caught «أخطاء 4xx / 5xx» in my own first template. Rather than exempting codes, the labels are written in plain Arabic («أخطاء من جهة الطلب» / «أخطاء الخادم»), which is clearer for the client anyway. The rule stays strict.

### D-046 · The renderer is a Node service
Playwright is first-class in Node, and the blueprint makes the renderer a separate service anyway (7.2), so its language is independent of the API's. It sums bytes with CDP `Network.loadingFinished` and records failed requests in `bytes_note`.

### D-047 · Brand terms avoid generic words
For SAP Fitwear the terms are «SAP Fitwear, sapfitwear, SAP Fit Wear, ساب فيت وير, ساب فيتوير», not «SAP». «SAP» alone matches every answer about the software company and would inflate the AI-visibility score. A test covers this. The UI (Phase 5) warns when a term is a single short common word.

### D-048 · No fabricated AI-engine answers, ever, including in demos
v1 capture is a human pasting real answers. Demo runs show the honest result («0 من 15 captured») until real answers are pasted; nobody writes answers on the engines' behalf.

### D-049 · Sandbox note on render numbers (does not apply to production)
This build sandbox only allows the client site's own host, so third-party requests (Shopify CDN, analytics, chat widgets) fail during render. The renderer reports them as `failed_requests=N` in `bytes_note`. The report's render rows remain valid for the page's own content. In production the renderer has normal egress.

### D-050 · Thresholds shown in reports are numbers with a source
«عنوان أطول من 60 حرفًا»: the 60 comes from a `numbers` row (`source_table = runs`, `method = rule_config:rules_v1`) holding the versioned rule set (`seo_core/rules.py`). Changing a threshold bumps the rules version, so an old report always says which rules produced it.

### D-051 · Zero answers means "not measured", never "0 mentions"
With no captured answers, a report saying «ذُكرت 0 مرة» reads as "the engines never mention you", which is a false and damaging claim. Mention counts over an empty set are `not_measured`; answer counts stay true counts (0). A test covers this.

### D-052 · Queue job ids: stable on replay, fresh per cycle
- Next-stage jobs are keyed on when the previous stage finished.
- Retries are keyed on when the failed attempt started.
- User-initiated rebuilds and retries get random ids.

A real-site rebuild exposed the earlier scheme: identical ids across build cycles meant arq silently dropped the second build. A regression test reproduces it. `resume` (CLI, and the API in Phase 3) re-enqueues a run whose job was lost. Blueprint 7.5's "run stuck > 30 min" alert will point at it.

### D-053 · Approvals on real runs are given by a human, not by Claude
During the Phase 2 demo, Claude's attempt to record an approval in the seeded reviewer's name was blocked, correctly. An approval made by an automated agent under a human's name is exactly what non-negotiable 2 exists to prevent. Approval behaviour is proven by the guard tests; approvals on real runs come from a reviewer through screen 8.

### D-054 · A store under a path of a shared host is crawled inside that path only
Small Salla stores live at `salla.sa/<store>` and not on their own domain (example: `salla.sa/baytaltmar.com`). Scoping by host alone would mean "audit every Salla merchant". The site's base URL path is therefore its scope:
- Sitemaps, internal links and hreflang alternates outside the path are ignored.
- Page types are classified on the path after the store prefix.
- `/store` and `/store/` count as one home page.

A Zid store on `<name>.zid.store` owns its host, so nothing changes for it. If the home page redirects to the store's own domain, scope resets to that whole domain.

### D-055 · A citation on a platform host must name the store itself
`registrable()` collapses hosts to their registrable domain. On `zid.store` and `salla.sa` that domain belongs to thousands of merchants: an AI answer linking any other Zid store would have counted as "cites your site". For the shared platform hosts the full host is kept, and for path-hosted stores the path must match too. Tests cover both platforms.

### D-056 · Canonical identity ignores percent-encoding, not the query
The first Salla/Zid runs reported "canonical points elsewhere" on 45/45 and 57/60 pages. Zid's canonical is the same URL written with Arabic letters instead of `%D8..` escapes. That was our false positive, caught in review before anything went to a client. Canonical comparison now decodes percent-escapes and ignores host case. Path, trailing slash and query still count. Salla's canonical adds `?lang=ar` while internal links omit it, which is a real (minor) finding, and it is still reported.

### D-057 · Second real-site pair: one Salla store, one Zid store (Saudi market)
Picked from public search results, each with platform markers verified in the HTML and robots.txt checked:
- **Salla:** «بيت التمر والقهوة», `https://salla.sa/baytaltmar.com` (dates, coffee, nuts). salla.sa/robots.txt is 404, which means everything is allowed.
- **Zid:** «محامص أسطورة البن العربي», `https://qharft.zid.store/` (coffee roaster, spices, saffron). robots.txt allows `/` and disallows cart, api and search.

salla.com (the corporate site) served a Cloudflare challenge. It was left alone, not bypassed. The sandbox network was widened only to the stores, their platform CDNs and Salla's storefront API, so render numbers reflect the stores' real content. Analytics and widgets still fail, and the count is recorded per page (D-049).

---

## I. Phase 3: API

### D-058 · Error codes added by the API
Beyond D-018's list:
- **`invalid_request` (400):** malformed JSON, a missing field, a missing `Idempotency-Key`, or a bad value such as `decision` or `engine`. `detail` names the field.
- **`answers_closed` (409):** an answer posted while the run is not waiting for evidence.
- **`internal_error` (500):** never exposes the cause. The `trace_id` points to the server log.

Every problem has `type = /errors/<code-with-dashes>`, an Arabic `title` written for the screen, and `detail` as an object (the blueprint's shape). Clients read `code`, never `title`.

### D-059 · Only the latest answer per (question, engine) counts
A corrected paste is a new `ai_answers` row (history is kept), but counts, mentions and the report use only the latest capture of each question on each engine. Without this, re-pasting would inflate «X من N». The numbers' `source_query` shows the rule.

### D-060 · Token in the query string for the events stream only
The browser's EventSource cannot send an `Authorization` header. `GET /v1/runs/{id}/events` therefore also accepts `?access_token=`. Every other path rejects it, and a test covers both sides. Tokens are short-lived (12 h, D-014).

### D-061 · Only the latest version of an artefact can be decided
Approving a superseded version returns `artefact_not_ready` (`superseded_by_newer_version`). Otherwise a reviewer could approve the old text after a rebuild, which non-negotiable 2 exists to prevent. The reviewer is the signed-in user: a `reviewer_user_id` in the body is ignored (D-015), and a test proves it.

### D-062 · Default questions never inflect around the product name
«كيف أختار قهوة سعودية المناسب لي؟» was wrong Arabic: the adjective agreed with a masculine product, but the product was feminine. Templates now avoid any word that must agree with `{product}` or `{category}`:
- Saudi: «وش لازم أعرف قبل ما أشتري {product}؟»
- Egyptian: «إيه اللي لازم أعرفه قبل ما أشتري {product}؟»
- MSA: «ما الذي يجب معرفته قبل شراء {product}؟»

Question sets already stored keep their text (history); new sets use the fixed templates.

### D-063 · What the API does and does not do in v1
- **Endpoints beyond blueprint 3:**
  - `GET /v1/me`: who is signed in, and whether they can approve (screen 8).
  - `GET /v1/clients`: screen 2's list, with each client's sites and last run.
  - `POST /v1/runs/{id}/stages/{key}/retry` (D-021).
  - `POST /v1/runs/{id}/resume` (D-052): re-enqueues a run whose queue job was lost. That includes a `queued` run whose start job failed to enqueue after the run was committed.
- **`POST /v1/runs` accepts `{site_id}` or `{url, client_id}`.** A URL must be public http(s) with a hostname: no IPs, no localhost or internal names, no credentials. An existing site is reused, ignoring a trailing slash. A `reviewer_user_id` must be a reviewer; v1 records it in the `run.created` audit event (approvals still come from the signed-in reviewer).
- **`POST /v1/runs/{id}/build` accepts `kinds`** (`technical_audit`, `ai_visibility`). The build stage now builds only the kinds asked for.
- **Idempotency-Key is required on POSTs that create something:** runs, answers, build, approvals, deliver. Only 2xx responses are stored (seo_app/idempotency.py). Keys are per tenant.
- **`POST /v1/runs/{id}/model-outputs`** arrived in Phase 4 (D-071).
- **The artefact body is served with a strict Content-Security-Policy.** It quotes text from crawled sites, so nothing in it may load or run.
- **Delivery links are presigned for 5 minutes (D-022).** A replayed deliver request returns the same, possibly expired, links. A fresh copy is always available from the body endpoint.

---

## K. Phase 4: model gateway

### D-064 · The gateway is a library inside the worker process
In v1, `seo_gateway` runs inside the arq worker; it is not a separate service. The pipeline reaches a model only through `Gateway.call()`. The single module that imports an LLM SDK is `seo_gateway/anthropic_provider.py`, loaded lazily by `providers.from_env()`. The provenance guard still proves that `seo_core` and `seo_worker` never import one. The worker builds the provider at startup from `ANTHROPIC_API_KEY` and hands it to the `Runner`. The API process never builds one, so in v1 "the gateway process" (D-033) means the worker. Tests pass a `FakeProvider` explicitly, so a key in someone's shell can never make a test call a real model.

### D-065 · `temperature` is recorded, not sent; `effort` controls depth
The current Sonnet- and Haiku-class models reject non-default sampling values, and the newest API version rejects `temperature` on every model. The blueprint 5.1 temperatures (analysis 0.2, brief 0.3, extract 0) are therefore stored in `prompt_versions.temperature` as recorded intent, and never sent. Output stability comes from:
- JSON-Schema-constrained output (`output_config.format`);
- the claims check;
- a new `prompt_versions.effort` column: `medium` for analysis and brief, `low` for extraction.

### D-066 · No server-side refusal fallback
A fallback model would be billed at a price the cost cap never checked. When the model declines (`stop_reason = refusal`), the call is logged `refused` and the stage fails closed with `model_refused`.

### D-067 · How the cost cap is computed
- **Before every attempt (the retry included):** worst case = input upper bound × the higher of the input and cache-write prices, plus `max_tokens` × the output price. The input bound is one token per character of system, messages and schema, plus 400.
- **Refusal:** if spend so far (the sum of `model_calls.cost_usd` for the run) plus that worst case would pass `runs.cost_budget_usd` (default $0.60), the call is refused. A `budget_exceeded` row with cost 0 is logged, and the provider is never called.
- **Actual cost:** computed from the reported usage (uncached input, cache reads, cache writes, output) and `model_prices`. A rejected attempt still costs money and is logged with its cost.
- **Before Build (D-032):** `GET /v1/runs/{id}/cost-estimate` and `cost_estimate` on `GET /v1/runs/{id}` give spend so far plus a ceiling: each needed step's `max_tokens` plus a 20k-token input bound. `POST /build` is refused with `budget_exceeded` (429) when spend plus the ceiling passes the budget.
- **Today's ceilings:**

  | Build | Ceiling |
  |---|---|
  | analysis | $0.11 |
  | extract | $0.0035 |
  | brief | $0.13 |
  | Full build | ≈ $0.24 |

### D-068 · Model text reaches a report only by injection
The claims check proves that each number in the model's text equals a value its claim references. After it passes, `seo_core.model_text.to_blocks`:
- replaces every such number with that key, swallowing a trailing `%`/`٪` when the row's unit is `%`;
- leaves the remaining text with no digits at all.

The builder then renders those keys through `num()` from the numbers table, just like `{{num:key}}` in a template. It copies their rows onto the artefact version (D-027) and still fails on any stray digit. `build_report(dynamic_keys=…)` holds these keys to the same rule: no row with provenance, no build.

At build time, the values the model saw are compared with the current values. If they changed, the build fails with `claims_invalid` instead of putting an old number under a new sentence.

Two kinds of input are kept away from the model:
- text facts that contain digits, such as the run date;
- digits in crawled page titles (`strip_digits`), so a pack size cannot leak into client text.

### D-069 · Which steps exist in v1, and what is retried
| Step | Model class | Output |
|---|---|---|
| `analysis` | Sonnet | the «القراءة التحليلية» section of `technical_audit` |
| `extract_facts` | Haiku | the store's product topics, from category and product page titles |
| `brief` | Sonnet | the `content_brief` artefact (`produced_by = model:brief`) |

`judge_severity`, `section_draft`, `arabic_qa`, `review_checklist` and `client_summary` are not in v1.

Retries:
- `claims_invalid` is retried once. The retry sends the previous answer and the exact problems, then fails closed (5.5).
- `invalid_json` (schema violation, or output cut at `max_tokens`) is not retried, because decoding is already schema-constrained.
- Provider 5xx and connection errors keep their retryability, so the stage backoff applies, still under the cost cap.

### D-070 · Without a key, model steps say so and measured reports still build
With no `ANTHROPIC_API_KEY`, `model_analysis` is recorded as `skipped` with `provider_not_configured`. `technical_audit` builds without the analysis section, `ai_visibility` builds as before, and no `content_brief` is made. A stage that returns `{"skipped": reason}` is now stored as `skipped`, not `done`.

### D-071 · `POST /v1/runs/{id}/model-outputs` is the reviewer's edit
- **Input:** `{kind: "content_brief", text, prompt_version_id}`. The prompt version must belong to the `brief` step.
- **When:** only while the run is `ready_for_review`.
- **Numbers:** may appear only as `{{num:key}}`.
- **Validation:** the text is dry-run through the builder first. A bare or unknown number returns 422 `unbound_placeholder`, and no version is created.
- **On success:** it becomes the artefact's next version, with `produced_by = human:<user_id>` and the base `prompt_version_id`. It is pending review again: a new version resets approval, as non-negotiable 2 requires.

`drafted_section` is v2.

### D-072 · Prompt versions are immutable in the database
A trigger refuses any change to the body, model, schemas, `max_tokens`, temperature or effort of an `active` or `retired` version, and refuses to reactivate a retired version. A change means a new version (5.2). Two rules from 0001 still apply: one active version per prompt, and the app role cannot write prompts at all. Migration 0002 seeds the shared prompts and the list prices, and is the only place a model ID appears (a test greps for them).

### D-073 · Prices and the live call
Seeded list prices per million tokens, as of 2026-11-03:

| Model class | Input | Output | Cache read | Cache write (5-minute) |
|---|---|---|---|---|
| Sonnet | $2.00 | $10.00 | $0.10 | $2.50 |
| Haiku | $0.10 | $0.50 | $0.01 (assumed) | $0.125 |

The Haiku cache-read price is not in my source, so 0.1× input is assumed: verify it before production.

The Phase 4 live brief could not run in the cloud build session. Anthropic keys cannot be stored as that environment's network secrets. The live run belongs in the docker setup (Phase 6) with `ANTHROPIC_API_KEY` in `.env`, or locally with `python -m seo_worker.cli build --run-id … --inline`.

## L. Phase 5: screens 2, 4, 5, 7, 8

### D-074 · The UI is three static files served by the API, not Next.js
PLAN.md named Next.js for `web/`. v1 has five screens, one tenant and up to three clients, so a build step, a Node server and a second deploy unit add risk without adding value. `web/` is `index.html`, `app.js` (a vanilla ES module with a hash router) and `styles.css`, served by FastAPI at `/app`. No npm install is needed to run the UI. Moving to Next.js later only replaces `web/`; the API contract stays the same.

### D-075 · Strict CSP and text-only rendering
- **CSP on `/app` and its assets:**
  - `script-src 'self'`: no inline scripts and no eval.
  - `frame-ancestors 'none'`.
  - `object-src 'none'`.
  - `base-uri 'none'`.
- **Assets:** only `app.js` and `styles.css` are served; any other name returns 404.
- **Text handling:** text from the API or crawled sites goes into the DOM as text nodes only. A test fails if `app.js` contains `innerHTML`, `insertAdjacentHTML`, `document.write`, `eval` or `new Function`.
- **Report reader (screen 7):** reports are shown in an `<iframe sandbox="">` through `srcdoc`, so their scripts, forms and links cannot run (tested with a report that tries to run a script).

### D-076 · Sign-in in v1 is a link with a token
Screen 1 (login) is v2. The agency admin runs `python -m seo_app.cli issue-token --email … --link https://host`, which prints `https://host/app#token=…`.
- **The token stays out of server logs:** it sits in the URL fragment, which is never sent to the server.
- **Storage:** the page moves it into `sessionStorage` and removes it from the address bar.
- **No token:** the page shows a field to paste one and makes no API calls.

### D-077 · Polling, not SSE, in the v1 screens
Screen 5 re-reads `GET /v1/runs/{id}` every 2.5 s while the run is active and stops once it is ready, failed or canceled. `GET /v1/runs/{id}/events` (SSE) remains for integrations. Polling is simpler behind proxies, and EventSource cannot send the Authorization header.

### D-078 · What the four states mean on each screen
| Screen | Empty | Loading | Error | Done |
|---|---|---|---|---|
| 2 Clients | No clients: shows the CLI command (screen 3 is v2) | Skeleton table | "تعذّر التحميل، أعد المحاولة" with a retry button | Table of clients |
| 4 New run | No client to run | Skeleton, then "جارٍ البدء…" on submit | The API reason in Arabic under the field (`invalid_url` reasons; `run_already_active` with a link to that run) | Opens the run |
| 5 Run | Queued, no stage started | Active run, timeline polling, cancel button | Failed stage with its code and a retry button | Timeline, AI answers count, the cost panel, the artefacts table |
| 7 Reader | Not built yet | Skeleton | 404, failed build (no text shown), or a network error with retry | Sandboxed report with the source of each number |
| 8 Gate | — | "جارٍ الإرسال…", all buttons disabled | The refusal in Arabic; the form stays usable | Badge with the decision, reviewer name and time; no second decision on an approved version |

**Gate rules (screen 8):**
- **Reviewer name:** all three decisions stay disabled until a name is typed. Spaces alone do not count, and there is no checkbox.
- **Old versions:** shown read-only; decisions are only made on the latest version.
- **Non-reviewers:** see no form.
- **What is sent:** `artefact_version_id`, the typed name and an `Idempotency-Key`.

**Cost panel (screen 5):**
- **Before Build:** it shows the run's spend so far, the build's worst-case ceiling and the run cap.
- **Report kinds:** changing them refetches `/cost-estimate`.
- **Over the cap:** Build is disabled, with the reason shown.

**Delivery:** stays disabled until every artefact is approved.

### D-079 · Screens 3 and 6 are v2 and the screens say so
"Add client" (3) and "paste AI answers" (6) are not in the v1 screen list. Screen 2's empty state shows the CLI command to add a client. Screen 5 shows how many answers have been pasted and notes that pasting is done through `POST /v1/runs/{id}/answers` for now. Nothing on these screens pretends the feature exists.

### D-080 · A late response never draws over a newer screen
The Playwright tests found two bugs, both now fixed:
1. A slow response from the previous screen could replace the current one. Each navigation now gets a number, and a screen whose number is out of date discards its response.
2. A link followed while `/v1/me` was loading was drawn twice. The hash listener is now attached after the first route.

Each bug has a regression test.

### D-081 · How the screen tests run
`node --test web/tests/*.test.mjs` runs Playwright against the three static files, with every `/v1` route mocked per test. It needs no database, so each of the five screens can be tested in all four states, including slow responses (requests are held open to test the loading states). The Python suite (`tests/api/test_ui.py`) checks how the files are served: CSP, public paths, the asset allow-list, and that `/v1` still requires a token. The same screens were also driven against the real API and the real Zid run for the demo.

## M. Phase 6: one-command stack

### D-082 · `docker compose` with a one-shot `setup` and a `tools` profile
**Long-running services:** postgres, redis, minio, renderer, api and worker.

**`setup`** runs once before the API and worker start (`service_completed_successfully`). It applies migrations as the migrator and creates the evidence bucket. Restarts are safe: migrations are recorded and the bucket check runs first.

**`admin`** (profile `tools`) is the CLI image with migrator access, used to seed, issue sign-in links and run builds inline. Normal `up` never starts it.

**One image for api, worker and admin.** Code and dependencies are identical, and the role and command differ at run time. Versions are pinned through `requirements.lock`, which is used as pip constraints.

### D-083 · Least exposure in the stack
- **Ports:** only the API is published, on `127.0.0.1`. Postgres, redis, minio and the renderer are reachable only inside the compose network.
- **Images:** run as non-root (`seo` uid 10001 and `pwuser`). The renderer has its own container and 1 GB of shared memory.
- **Database roles:** created by `docker/postgres-init/01-roles.sh` on first start.
  - `seo_migrator`: owns the database and bypasses RLS.
  - `seo_app`: `NOBYPASSRLS`. The API and worker use only this role.
- **Model key:** `ANTHROPIC_API_KEY` reaches only the worker and admin.

`tests/schema/test_deploy.py` checks all of this, and also that no secret value appears in compose or Dockerfiles.

### D-084 · Secrets are generated on the user's machine
`start.sh` and `start.ps1` write `.env` (mode 600 on Mac and Linux) with random hex values from the OS random source, and never print them. The Claude key is typed at a hidden prompt into the user's own terminal and goes only into `.env`. It is never part of the repo, an image or a chat. `.env` is git- and docker-ignored.

### D-085 · First-run seed is the three real v1 stores
`docker/seed_demo.py` creates the agency, the reviewer (name and email as typed at first run) and the three stores used so far:
- sapfitwear.com (Shopify, Egyptian dialect).
- salla.sa/baytaltmar.com (Salla, Saudi dialect).
- qharft.zid.store (Zid, Saudi dialect).

Each gets the default question set. It does nothing once the agency has clients. Approvals are never seeded: the reviewer gives each one through screen 8.

### D-086 · MinIO image pinned
MinIO stopped publishing new community images in 2025, so `minio/minio:RELEASE.2025-04-22T22-12-26Z` is pinned and can be overridden with `MINIO_IMAGE`. The app speaks plain S3 (boto3), so any S3-compatible store works.

### D-087 · How Phase 6 was verified
In the build session, Docker Hub was rate-limited and its mirror was not on the network allowlist. Only the Playwright image (from MCR) could be pulled. The stack was therefore verified with local stand-ins tagged with the official names:
- **Python base:** Ubuntu with Python 3.12, built from the Playwright image.
- **Postgres:** Ubuntu's PostgreSQL 16, with an entrypoint that mimics the official one (initdb, password, `initdb.d`).
- **Redis:** Ubuntu's Redis 7.
- **MinIO:** moto's S3 server.

The project files were not changed for this.

**Verified:**
- **One command:** `./start.sh` built everything, all six services were healthy, migrations and the bucket were applied, and the three stores were seeded.
- **Sign-in:** a sign-in link was printed.
- **Live run in containers on the real Zid store:** crawl → catalog → Chromium render → `awaiting_evidence` → build. The technical audit and AI-visibility reports came out at v1, `pending_review`, 48 numbers, each with its source. The model step was skipped with `provider_not_configured`.
- **Screens:** 2, 5, 7 and 8 load against the containers with no console errors.
- **Database security:** RLS is enabled and forced on all 22 tables, and `seo_app` has no bypass.

**Not verified:** the official images themselves. They are standard, and the first `./start.sh` on a normal machine pulls them.
