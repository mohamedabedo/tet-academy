# ROADMAP.md — from internal tool to SaaS

The goal: an integrated SEO platform where an agency or a store owner can analyse a site, see the problems with evidence, get the content and the fixes written by AI, and act on them. It covers technical SEO, content, AI visibility (GEO/AEO), links and conversion (CRO), sold on subscription.

Every stage keeps the three rules that make the product trustworthy, and that competitors built on raw LLM output cannot claim:
1. **Every number has a source.** No invented statistics in any report or article.
2. **A human approves before anything ships.**
3. **Each customer's data is isolated** (RLS from day one).

## v1 — "works safely for one agency" (current build, 4–6 weeks)
- Crawl + technical audit + render gap (JS) + AI visibility (manual paste + automatic scoring).
- Technical audit report + content brief + drafted section, written by Sonnet-class, with every number sourced.
- Approval gate. Nothing is applied automatically.
- 1 tenant, up to 3 clients, manual runs.

## v2 — "internal product" (6–10 weeks after v1)
- **Scale:** horizontal workers, weekly schedule, run-over-run trend (did the fixes work?).
- **AI visibility via APIs:** Perplexity, Gemini and OpenAI, with cost tracked per call; screen 6 automated.
- **Content at scale:** full articles from briefs (outline → sections → Arabic QA by a second model → human approval), with a brand glossary per client.
- **Technical SEO fix packs:** ready-to-paste JSON-LD, meta titles and descriptions, canonical/robots fixes, each tied to the page and the finding that justifies it.
- **Data connectors:** Google Search Console + GA4, for real clicks, impressions and conversions. These are the measured facts CRO needs.
- Real multi-tenancy + RBAC + quotas. Evaluation suite + Arabic judge.

## v3 — "sold" (12+ weeks)
- Self-signup, subscription plans (Pilot / Pro / Agency), billing, white-label reports.
- **CRO module:** funnel facts from GA4 (landing → product → cart → checkout), page-speed and UX checks from the renderer, then hypotheses and A/B test briefs. Every recommendation cites a measured number; the model proposes, the human decides.
- **Backlinks:** gap analysis and outreach lists from a *bought* data API (e.g. DataForSEO or Ahrefs). The blueprint says do not build our own backlink index: it would cost millions of crawled pages for no advantage.
- **"Take action" integrations:** push approved changes to Salla / Zid / Shopify (meta, schema, content). Always behind a named approval; `applied` becomes true only through this path.
- Public API + webhooks; automatic competitor comparison, with a clear warning about measurement limits.

## Never built (blueprint section 8)
A public web index, our own backlink database, a per-keyword rank tracker, a custom language model, a full CMS, or storing every page forever.

## Pricing hypothesis (to validate after v1, not a decision)
| Plan | For | Hypothesis |
|---|---|---|
| Pilot | one store | 1 site, monthly run, report + briefs |
| Pro | growing store / in-house marketer | 3 sites, weekly runs, articles + fix packs, GSC/GA4 |
| Agency | agencies (Gulf/Egypt) | 15+ clients, white-label, CRO module, team roles |

The differentiator to market is: **Arabic-first, and every number is provable.** Most AI SEO tools generate confident Arabic text with made-up figures, and that is exactly what agencies get burned by in front of clients.
