-- 0001_core down: removes everything 0001_core.up.sql created.
drop table if exists idempotency_keys, audit_events, approvals, numbers, artefact_versions,
  artefacts, model_calls, ai_answers, evidence_blobs, render_gaps, page_facts, pages,
  run_stages, runs, model_prices, prompt_versions, prompts, question_sets, sites, clients,
  users, tenants cascade;
drop function if exists audit_row(), forbid_change(), approvals_check_reviewer(),
  app_current_tenant();
revoke usage on schema public from {{app_role}};
drop extension if exists citext;
