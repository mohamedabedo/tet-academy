-- 0002_model_layer down: removes everything 0002_model_layer.up.sql created.
-- Rows that reference the seeded prompt versions (model_calls, artefact_versions) keep
-- their history: the reference is cleared, not the row.
update artefact_versions set prompt_version_id = null where prompt_version_id in
  (select v.id from prompt_versions v join prompts p on p.id = v.prompt_id
   where p.tenant_id is null and p.key in ('analysis','brief','extract_facts'));
update model_calls set prompt_version_id = null where prompt_version_id in
  (select v.id from prompt_versions v join prompts p on p.id = v.prompt_id
   where p.tenant_id is null and p.key in ('analysis','brief','extract_facts'));
drop trigger if exists prompt_versions_frozen on prompt_versions;
drop function if exists prompt_versions_frozen();
delete from prompt_versions where prompt_id in
  (select id from prompts where tenant_id is null and key in ('analysis','brief','extract_facts'));
delete from prompts where tenant_id is null and key in ('analysis','brief','extract_facts');
delete from model_prices where tenant_id is null and model in ('claude-sonnet-5-5','claude-haiku-5-5')
  and effective_from = '2026-11-03';
alter table model_calls drop column if exists cache_write_tokens, drop column if exists attempt,
  drop column if exists stop_reason, drop column if exists error_detail;
alter table model_prices drop column if exists cache_write_per_mtok;
alter table prompt_versions drop column if exists effort;
