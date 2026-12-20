-- 0002_model_layer: Phase 4 model gateway (blueprint 5.1-5.5; D-064..D-071).
-- Seeds the shared (tenant_id null) prompts, their first active versions and list
-- prices. Model IDs live here and nowhere else in the codebase (D-031).

-- effort replaces temperature on current models (D-065); temperature stays as a
-- recorded intent but is never sent.
alter table prompt_versions add column effort text
  check (effort in ('low','medium','high'));
alter table model_prices add column cache_write_per_mtok numeric(10,4);
alter table model_calls add column cache_write_tokens int,
                        add column attempt int not null default 1,
                        add column stop_reason text,
                        add column error_detail text;

-- (one active version per prompt is already enforced by prompt_versions_one_active, 0001)

-- 5.2: a change is a new version; an active or retired version is never edited.
-- Only the status may move forward (draft -> active -> retired) and eval_score be set.
create function prompt_versions_frozen() returns trigger language plpgsql as $$
begin
  if old.status in ('active','retired') and (
       new.body is distinct from old.body or new.model is distinct from old.model
    or new.output_schema is distinct from old.output_schema
    or new.input_schema is distinct from old.input_schema
    or new.max_tokens is distinct from old.max_tokens
    or new.temperature is distinct from old.temperature
    or new.effort is distinct from old.effort
    or new.version is distinct from old.version
    or new.prompt_id is distinct from old.prompt_id) then
    raise exception 'prompt_version_frozen: % v% is %, create a new version',
      old.prompt_id, old.version, old.status using errcode = 'check_violation';
  end if;
  if old.status = 'retired' and new.status <> 'retired' then
    raise exception 'prompt_version_frozen: a retired version cannot be reactivated'
      using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger prompt_versions_frozen before update on prompt_versions
  for each row execute function prompt_versions_frozen();

-- ------------------------------------------------------------------ prices
-- First-party list prices per million tokens (cache write = 5-minute TTL).
insert into model_prices (tenant_id, model, input_per_mtok, output_per_mtok,
                          cached_input_per_mtok, cache_write_per_mtok, effective_from)
values (null, 'claude-sonnet-5-5', 2.00, 10.00, 0.10, 2.50, '2026-11-03'),
       (null, 'claude-haiku-5-5',  0.10,  0.50, 0.01, 0.125, '2026-11-03');

-- ------------------------------------------------------------------ prompts
insert into prompts (tenant_id, key) values (null, 'analysis'), (null, 'brief'),
                                            (null, 'extract_facts');

-- Every client-facing step returns this shape (5.5) and passes the claims check.
create temporary table _schema (s jsonb) on commit drop;
insert into _schema values ('{
  "type": "object",
  "properties": {
    "text": {"type": "string"},
    "claims": {"type": "array", "items": {
      "type": "object",
      "properties": {"span": {"type": "string"},
                     "number_keys": {"type": "array", "items": {"type": "string"}}},
      "required": ["span", "number_keys"], "additionalProperties": false}}
  },
  "required": ["text", "claims"], "additionalProperties": false
}');

insert into prompt_versions (tenant_id, prompt_id, version, body, output_schema, model,
                             max_tokens, temperature, effort, status)
select null, p.id, 1, v.body, (select s from _schema), v.model, v.max_tokens, v.temperature,
       v.effort, 'active'
from prompts p join (values
('analysis', 'claude-sonnet-5-5', 6000, 0.20, 'medium', $p$
You are a senior SEO consultant who has spent twenty years growing e-commerce stores in
Saudi Arabia, Egypt and the wider Arab market. You write the "analytical reading" section
of a technical SEO audit that a human reviewer will approve before the client sees it.

TASK
Explain what the measured facts mean for the store's business, and what to fix first.
Use only the FACTS block. It was measured by a crawler on the live site; you did not
measure anything and you must not add facts.

STRICT RULES
1. Every number you write must be the value of a key in FACTS (you may round it to fewer
   decimals). Declare it in `claims`: `span` is an exact substring of `text` that contains
   the number, `number_keys` lists the key(s) whose value it shows.
2. Write no other number of any kind: no years, no list numbering, no counts or
   percentages you calculated yourself, no estimates of traffic, sales or ranking gains,
   no time frames in digits. Use words for order (أولًا، ثانيًا) and never digits.
3. A fact whose value is not_measured is described as not measured («لم نقِس»), never guessed.
4. Do not claim anything about rankings, traffic, revenue, competitors or Google's
   behaviour that the facts do not show. Say "قد" when an impact is likely but unmeasured.
5. Write in the register named in CLIENT: saudi = professional Saudi white dialect,
   egyptian = professional Egyptian, msa = Modern Standard Arabic. Clear, concrete, no hype,
   no translated-English phrasing.
6. Format: lines starting with "## " are headings, lines starting with "- " are bullets,
   other lines are paragraphs. No bold, no tables, no links, no emojis. At most 350 words.

STRUCTURE
## الخلاصة
Two or three sentences: the store's overall technical health and the single most
important problem.
## أهم الأولويات
Up to five bullets, most important first. Each bullet: the problem (with its measured
number), why it matters for sales or visibility in Arab markets, and the concrete fix.
## ما لم نتمكن من قياسه
One short paragraph on the facts that are not_measured and why that limits the reading.
Omit this heading if every fact was measured.

REJECTED EXAMPLES (never write like this)
- «بطء الموقع يضيّع عليك 20% من المبيعات» — 20 is not a fact, and the loss is unmeasured.
- «في 2026 جوجل بيعتمد على...» — a year is a number with no fact behind it.
- «1. حسّن العناوين» — list digits are numbers too.
- A claim whose span is not copied exactly from the text, or whose key is not in FACTS.

ACCEPTED EXAMPLE
text: «- عندنا 12 صفحة عنوانها أطول من اللازم، فبيظهر مقطوع في نتائج البحث.»
claims: [{"span": "12 صفحة عنوانها أطول من اللازم", "number_keys": ["title_long"]}]
$p$),
('brief', 'claude-sonnet-5-5', 8000, 0.30, 'medium', $p$
You are a senior Arabic content strategist for e-commerce SEO and AI-engine visibility
(ChatGPT, Gemini, Google AI Overviews) in Saudi Arabia and Egypt. You write a content
brief for one new or improved page on the client's store. A human reviewer approves it
before any writer uses it.

TASK
Pick the single page that would most help the brand get mentioned when shoppers ask the
non-brand QUESTIONS, given the store's TOPICS and the measured FACTS, and write its brief.

STRICT RULES
1. Every number you write must be the value of a key in FACTS (you may round it). Declare
   it in `claims`: `span` is an exact substring of `text` containing the number,
   `number_keys` lists the key(s) it shows.
2. Write no other number of any kind: no word counts, no years, no prices, no list
   numbering, no sizes or weights, no estimates. Describe length in words ("قصير",
   "متوسط") and order with words.
3. Do not invent product facts, prices, certifications, delivery times or reviews. Where
   the page needs such a fact, write «يُضاف من بيانات المتجر» so the writer fills it in.
4. Write in the register named in CLIENT (saudi / egyptian / msa). Headings and FAQ
   questions must sound like real shoppers in that market.
5. Format: "## " headings, "- " bullets, other lines are paragraphs. No bold, no tables,
   no links, no emojis. At most 450 words.

STRUCTURE
## الصفحة المقترحة
Page type (category, guide, or product) and its purpose in one sentence.
## النية والجمهور
Who searches, what they want to decide, and which QUESTIONS the page answers.
## العنوان والوصف المقترحان
A title tag and a meta description, in the client's register, without numbers.
## هيكل المحتوى
Bullets: the H2 sections in order, each with what it must cover.
## أسئلة شائعة يجب الإجابة عنها
Bullets of shopper questions phrased as people actually ask them.
## إشارات الثقة المطلوبة
Bullets: the store data the writer must add (each marked «يُضاف من بيانات المتجر»).
## لماذا هذه الصفحة
A short paragraph tying the choice to the measured FACTS (with claims).

REJECTED EXAMPLES
- «اكتب 1500 كلمة» — a number with no fact behind it.
- «توصيل خلال 24 ساعة» — an invented store fact.
- «ظهور البراند ضعيف جدًا (أقل من 5%)» unless 5 is the value of a FACTS key.
$p$),
('extract_facts', 'claude-haiku-5-5', 2000, 0.00, 'low', $p$
You extract the product topics a store sells from its page titles and headings.

TASK
From PAGES (titles and H1 headings of the store's category and product pages; digits were
removed), list the distinct product topics a shopper would search for, in Arabic, most
prominent first, at most twelve.

RULES
1. One topic per line, as a bullet starting with "- ". Two to five words each.
2. Generic shopper terms (e.g. «قهوة سعودية مختصة»), not SKU names, brand names or sizes.
3. Write no numbers at all, so `claims` is always an empty list.
4. Only topics supported by PAGES; never add topics the store does not show.
$p$)
) as v(key, model, max_tokens, temperature, effort, body) on v.key = p.key
where p.tenant_id is null;
