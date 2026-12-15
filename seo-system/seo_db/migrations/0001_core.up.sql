-- 0001_core: the full v1 data model (blueprint section 2, nothing trimmed)
-- plus the additions recorded in DECISIONS.md (D-003, D-004, D-006, D-007,
-- D-008, D-010, D-012), RLS on every table, and app-role grants.
-- {{app_role}} is substituted by seo_db.migrate with a quoted identifier.

create extension if not exists citext;

-- ------------------------------------------------------------ tenancy helper
-- Fails closed: unset or empty app.tenant_id -> null -> matches no row (D-013).
create function app_current_tenant() returns uuid
  language sql stable
  as $$ select nullif(current_setting('app.tenant_id', true), '')::uuid $$;

-- ------------------------------------------------------------ 2.1 identity
create table tenants (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  plan text not null default 'pilot' check (plan in ('pilot','pro','agency')),
  status text not null default 'active' check (status in ('active','suspended')),
  data_region text not null default 'eu' check (data_region in ('eu','me')),
  created_at timestamptz default now(),
  deleted_at timestamptz
);

create table users (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  email citext not null,
  name_ar text not null,
  role text not null check (role in ('owner','manager','reviewer','viewer')),
  is_reviewer boolean not null default false,
  created_at timestamptz default now(),
  deleted_at timestamptz,
  unique (tenant_id, email)
);

create table clients (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  name_ar text not null,
  brand_terms text[] not null default '{}',
  brand_domain text,
  -- {"currency":"ر.س","market":"sa","dialect":"saudi","tz":"Asia/Riyadh","digits":"latn","term_map":{}}
  glossary jsonb not null default '{}',
  reviewer_user_id uuid references users(id),
  created_at timestamptz default now(),
  deleted_at timestamptz
);

create table sites (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  client_id uuid not null references clients(id),
  base_url text not null,
  platform text check (platform in ('salla','zid','shopify','woocommerce','custom')),
  crawl_policy jsonb not null default '{"max_pages":60,"delay_s":0.6,"respect_robots":true}',
  created_at timestamptz default now(),
  deleted_at timestamptz,
  unique (tenant_id, client_id, base_url)
);

-- D-006: AI-visibility question sets (no table in the blueprint).
create table question_sets (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  client_id uuid not null references clients(id),
  name text not null,
  -- [{"question_id":"q1","question_text":"...","intent":"best_of","is_brand":false}]
  questions jsonb not null default '[]',
  engines text[] not null default '{chatgpt,gemini,google_ai_overview}',
  created_at timestamptz default now()
);

-- ------------------------------------------------------------ 2.6 model layer
-- (created before 2.5 because artefact_versions references them)
create table prompts (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid references tenants(id),            -- null = shared across tenants
  key text not null check (key in ('extract_facts','judge_severity','analysis','brief',
                                   'section_draft','arabic_qa','review_checklist','client_summary')),
  created_at timestamptz default now(),
  unique nulls not distinct (tenant_id, key)
);

create table prompt_versions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid references tenants(id),            -- D-004: mirrors prompts.tenant_id
  prompt_id uuid not null references prompts(id),
  version int not null,
  body text not null,
  input_schema jsonb, output_schema jsonb,
  model text not null, max_tokens int not null, temperature numeric(3,2),
  status text not null default 'draft' check (status in ('draft','active','retired')),
  eval_score numeric(4,2),
  created_by uuid, created_at timestamptz default now(),
  unique (prompt_id, version)
);
create unique index prompt_versions_one_active on prompt_versions (prompt_id) where status = 'active';

-- D-012: prices per model; a call with no price row fails closed.
create table model_prices (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid references tenants(id),            -- null = shared list price
  model text not null,
  input_per_mtok numeric(10,4) not null,
  output_per_mtok numeric(10,4) not null,
  cached_input_per_mtok numeric(10,4),
  effective_from timestamptz not null default now(),
  created_at timestamptz default now(),
  unique nulls not distinct (tenant_id, model, effective_from)
);

-- ------------------------------------------------------------ 2.2 runs and stages
create table runs (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  site_id uuid not null references sites(id),
  requested_by uuid not null references users(id),
  status text not null default 'queued' check (status in
    ('queued','measuring','awaiting_evidence','generating','ready_for_review',
     'delivered','failed','canceled')),
  idempotency_key text,
  question_set_id uuid references question_sets(id),
  started_at timestamptz, finished_at timestamptz,
  error_code text, error_detail jsonb,
  cost_usd numeric(10,4) default 0,
  cost_budget_usd numeric(10,4) not null default 0.60,   -- D-003
  created_at timestamptz default now(),
  deleted_at timestamptz,
  unique (tenant_id, idempotency_key)
);
-- run_already_active, enforced by the database, not just the API.
create unique index runs_one_active_per_site on runs (site_id)
  where status in ('queued','measuring','awaiting_evidence','generating') and deleted_at is null;

create table run_stages (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  run_id uuid not null references runs(id) on delete cascade,
  key text not null check (key in ('crawl','catalog','render','measure','aivis_score',
                                   'model_analysis','build')),
  status text not null check (status in ('pending','running','done','failed','skipped',
                                         'awaiting_input')),
  attempt int not null default 0,
  started_at timestamptz, finished_at timestamptz,
  metrics jsonb,
  log_ref text,
  error_code text, error_detail jsonb,
  created_at timestamptz default now(),
  unique (run_id, key)
);

-- ------------------------------------------------------------ 2.3 measured facts
create table pages (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  run_id uuid not null references runs(id) on delete cascade,
  url text not null, final_url text, status int, redirect_chain jsonb,
  page_type text check (page_type in ('home','category','product','blog','static','other')),
  lang text, dir text, bytes_html int, ttfb_ms int,
  title text, title_len int, meta_description text, desc_len int,
  h1_count int, h2_count int,
  canonical text, canonical_self boolean,
  meta_robots text, noindex boolean, viewport boolean,
  jsonld_types text[], jsonld_error boolean,
  internal_links int, external_links int,
  words_server int, arabic_share numeric(4,3),
  blocked_by_bot_protection boolean default false,
  evidence_html_ref text,
  created_at timestamptz default now(),
  unique (run_id, url)
);

create table page_facts (
  id bigserial primary key,
  tenant_id uuid not null references tenants(id),
  run_id uuid not null references runs(id) on delete cascade,
  page_id uuid references pages(id) on delete cascade,
  key text not null,
  value_text text, value_num numeric, unit text,
  method text not null,
  measured_at timestamptz not null default now(),
  evidence_ref text
);
create index on page_facts (run_id, key);

create table render_gaps (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  run_id uuid not null references runs(id) on delete cascade,
  page_id uuid references pages(id) on delete cascade,
  server_words int, rendered_words int,
  server_internal_links int, rendered_internal_links int,
  requests int, bytes_measurable int, bytes_note text,
  measured_at timestamptz default now(),
  unique (run_id, page_id)
);

-- ------------------------------------------------------------ 2.4 evidence
create table evidence_blobs (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  storage_key text not null,
  sha256 text not null,
  mime text not null,
  bytes int not null,
  created_at timestamptz default now(),
  unique (tenant_id, storage_key)
);

create table ai_answers (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  run_id uuid not null references runs(id) on delete cascade,
  question_id text not null, question_text text not null,
  engine text not null check (engine in ('andi','chatgpt','perplexity','gemini','copilot',
                                         'google_ai_overview')),
  capture_method text not null check (capture_method in ('api','browser_automation','human_paste')),
  captured_by uuid references users(id),
  captured_at timestamptz not null,
  answer_text text not null,
  answer_blob_id uuid references evidence_blobs(id),
  brand_mentioned boolean, brand_terms_matched text[], brand_cited_domain boolean,
  domains_seen text[], answer_words int,
  scored_by text not null default 'string_match_v1',
  created_at timestamptz default now(),
  unique (run_id, question_id, engine, captured_at)
);

-- ------------------------------------------------------------ model calls
create table model_calls (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  run_id uuid references runs(id) on delete cascade,
  prompt_version_id uuid references prompt_versions(id),
  model text not null, purpose text not null,
  input_tokens int, output_tokens int, cached_tokens int,
  cost_usd numeric(10,5),
  latency_ms int,
  status text not null check (status in ('ok','invalid_json','refused','error',
                                         'claims_invalid','budget_exceeded')),
  request_ref text, response_ref text,
  created_at timestamptz default now()
);

-- ------------------------------------------------------------ 2.5 outputs, numbers, approvals
create table artefacts (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  run_id uuid not null references runs(id) on delete cascade,
  kind text not null check (kind in ('technical_audit','content_brief','drafted_section',
                                     'ai_visibility','client_summary')),
  created_at timestamptz default now(),
  deleted_at timestamptz
);

create table artefact_versions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  artefact_id uuid not null references artefacts(id) on delete cascade,
  version int not null,
  render_format text not null check (render_format in ('md','html','pdf')),
  body_ref text not null,
  produced_by text not null,              -- builder:v1 | model:<prompt key> | human:<user_id>
  prompt_version_id uuid references prompt_versions(id),
  model_call_id uuid references model_calls(id),
  build_ok boolean not null default true,
  build_error text,
  created_at timestamptz default now(),
  unique (artefact_id, version)
);

-- The heart of the system: every number in every output version.
create table numbers (
  id bigserial primary key,
  tenant_id uuid not null references tenants(id),
  artefact_version_id uuid not null references artefact_versions(id) on delete cascade,
  key text not null,
  value_num numeric, value_text text,
  unit text,
  source_table text not null check (source_table in
    ('pages','page_facts','render_gaps','ai_answers','runs','run_stages')),
  source_id text,
  source_query text,
  method text not null check (length(btrim(method)) > 0),
  measured_at timestamptz not null,
  evidence_ref text,
  created_at timestamptz default now(),
  check (value_num is not null or value_text is not null),
  unique (artefact_version_id, key)
);

create table approvals (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  artefact_version_id uuid not null references artefact_versions(id),
  decision text not null check (decision in ('approve','reject','request_changes')),
  reviewer_user_id uuid not null references users(id),
  reviewer_name_snapshot text not null check (length(btrim(reviewer_name_snapshot)) > 0),
  decided_at timestamptz not null default clock_timestamp(),  -- distinct per decision, even within one transaction
  note text,
  ip inet, user_agent text,
  -- D-010: v1 never applies anything. Lifting this is a deliberate migration.
  applied boolean not null default false,
  applied_at timestamptz, applied_by uuid,
  constraint approvals_v1_never_applied
    check (applied = false and applied_at is null and applied_by is null)
);
create index on approvals (artefact_version_id, decided_at desc);

create table audit_events (
  id bigserial primary key,
  tenant_id uuid not null references tenants(id),
  actor_user_id uuid,
  actor_type text not null check (actor_type in ('user','system','model')),
  entity text not null, entity_id text not null,
  action text not null,
  detail jsonb,
  at timestamptz not null default now()
);
create index on audit_events (tenant_id, at desc);

-- Idempotency-Key storage for creating POSTs (section 3).
create table idempotency_keys (
  tenant_id uuid not null references tenants(id),
  key text not null,
  method text not null, path text not null,
  request_hash text not null,
  status_code int, response_body jsonb, resource_id text,
  created_at timestamptz default now(),
  primary key (tenant_id, key)
);

-- ------------------------------------------------------------ database-enforced rules

-- An approval needs a reviewer of the same tenant with is_reviewer = true,
-- and a version that built cleanly. Enforced here as well as in the service.
create function approvals_check_reviewer() returns trigger language plpgsql as $$
declare ok boolean; built boolean;
begin
  select true into ok from users
   where id = new.reviewer_user_id and tenant_id = new.tenant_id
     and is_reviewer and deleted_at is null;
  if ok is null then
    raise exception 'approval_requires_reviewer' using errcode = 'P0001';
  end if;
  select build_ok into built from artefact_versions
   where id = new.artefact_version_id and tenant_id = new.tenant_id;
  if built is distinct from true then
    raise exception 'artefact_not_ready' using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger approvals_check_reviewer before insert on approvals
  for each row execute function approvals_check_reviewer();

-- Append-only: approvals, numbers and audit_events are never edited.
create function forbid_change() returns trigger language plpgsql as $$
begin
  raise exception '% is append-only', tg_table_name using errcode = 'P0001';
end $$;
create trigger approvals_append_only before update or delete on approvals
  for each row execute function forbid_change();
create trigger numbers_append_only before update on numbers
  for each row execute function forbid_change();
create trigger audit_events_append_only before update or delete on audit_events
  for each row execute function forbid_change();

-- D-008: row audit on low-volume, high-stakes tables.
create function audit_row() returns trigger language plpgsql as $$
declare r jsonb; o jsonb; t uuid; d jsonb;
begin
  r := to_jsonb(case when tg_op = 'DELETE' then old else new end);
  t := coalesce((r->>'tenant_id')::uuid, case when tg_table_name = 'tenants' then (r->>'id')::uuid end);
  if t is null then return null; end if;               -- shared rows: written by migrations
  if tg_op = 'UPDATE' then
    o := to_jsonb(old);
    select jsonb_object_agg(k, r->k) into d from jsonb_object_keys(r) k where r->k is distinct from o->k;
  end if;
  insert into audit_events (tenant_id, actor_user_id, actor_type, entity, entity_id, action, detail)
  values (t,
          nullif(current_setting('app.user_id', true), '')::uuid,
          coalesce(nullif(current_setting('app.actor_type', true), ''), 'system'),
          tg_table_name, r->>'id', tg_table_name || '.' || lower(tg_op), d);
  return null;
end $$;

do $$
declare t text;
begin
  foreach t in array array['tenants','users','clients','sites','question_sets','runs',
                           'artefacts','artefact_versions','approvals','prompts','prompt_versions']
  loop
    execute format('create trigger %I after insert or update or delete on %I
                    for each row execute function audit_row()', t || '_audit', t);
  end loop;
end $$;

-- ------------------------------------------------------------ RLS (non-negotiable 4)
do $$
declare t text;
begin
  -- standard tenant-owned tables
  foreach t in array array['users','clients','sites','question_sets','runs','run_stages',
                           'pages','page_facts','render_gaps','evidence_blobs','ai_answers',
                           'model_calls','artefacts','artefact_versions','numbers','approvals',
                           'audit_events','idempotency_keys']
  loop
    execute format('alter table %I enable row level security', t);
    execute format('alter table %I force row level security', t);
    execute format('create policy tenant_isolation on %I
                    using (tenant_id = app_current_tenant())
                    with check (tenant_id = app_current_tenant())', t);
  end loop;

  -- shared-or-own tables: read shared rows, write only your own
  foreach t in array array['prompts','prompt_versions','model_prices']
  loop
    execute format('alter table %I enable row level security', t);
    execute format('alter table %I force row level security', t);
    execute format('create policy tenant_read on %I for select
                    using (tenant_id is null or tenant_id = app_current_tenant())', t);
    execute format('create policy tenant_write on %I for all
                    using (tenant_id = app_current_tenant())
                    with check (tenant_id = app_current_tenant())', t);
  end loop;
end $$;

alter table tenants enable row level security;
alter table tenants force row level security;
create policy tenant_isolation on tenants
  using (id = app_current_tenant()) with check (id = app_current_tenant());

-- ------------------------------------------------------------ grants for the app role
grant usage on schema public to {{app_role}};
grant select, insert, update, delete on all tables in schema public to {{app_role}};
grant usage, select on all sequences in schema public to {{app_role}};
-- tenants are created by admins, not the app
revoke insert, delete on tenants from {{app_role}};
-- append-only for the app as well
revoke update, delete on approvals, numbers, audit_events from {{app_role}};
-- shared catalogues are read-only for the app in v1
revoke insert, update, delete on prompts, prompt_versions, model_prices from {{app_role}};
revoke insert, update, delete on schema_migrations from {{app_role}};
