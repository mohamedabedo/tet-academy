"""Pure-library tests: crawler politeness, catalogue, scoring, report, state table."""
from __future__ import annotations

from decimal import Decimal

import httpx
import pytest

from seo_core import run_state
from seo_core.aivis import default_questions, domains_in, normalize_ar, score_answer
from seo_core.catalog import catalog_page
from seo_core.crawl import (BotProtection, Crawler, RobotsDisallow, crawl, is_bot_challenge,
                            parse_robots, plan_crawl)
from seo_core.report import BuildError, build_report

UA = "SEOPilotBot/1.0"


def site(routes: dict):
    """httpx transport serving `routes`: path -> (status, headers, body)."""
    calls = []

    def handler(req: httpx.Request):
        calls.append(str(req.url))
        status, headers, body = routes.get(req.url.path, (404, {}, ""))
        return httpx.Response(status, headers=headers, content=body.encode())
    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://s.test")
    return Crawler(UA, client=client, sleep=lambda s: None), calls


HOME = ('<html lang="ar" dir="rtl"><head><title>متجر تمر</title></head><body><nav></nav>'
        + "".join(f'<a href="/products/p{i}">p</a>' for i in range(12)) + "</body></html>")


# ------------------------------------------------------------- robots / politeness
def test_robots_longest_match_allow_beats_disallow():
    r = parse_robots("User-agent: *\nDisallow: /products\nAllow: /products/public\n", UA)
    assert r.allowed("https://s.test/products/public/x")
    assert not r.allowed("https://s.test/products/secret")


def test_content_signal_search_no_is_a_disallow():
    r = parse_robots("User-agent: *\nAllow: /\nContent-Signal: search=no, ai-train=no\n", UA)
    assert not r.allowed("https://s.test/")


def test_robots_disallowing_the_site_raises_robots_disallow():
    c, _ = site({"/robots.txt": (200, {}, "User-agent: *\nDisallow: /\n")})
    with pytest.raises(RobotsDisallow) as e:
        plan_crawl(c, "https://s.test/", 10)
    assert e.value.code == "robots_disallow" and e.value.retryable is False


def test_disallowed_urls_are_never_fetched():
    c, calls = site({"/robots.txt": (200, {}, "User-agent: *\nDisallow: /products/p1\n"
                                     "Sitemap: https://s.test/sm.xml\n"),
                     "/": (200, {}, HOME),
                     "/sm.xml": (200, {}, "<urlset><url><loc>https://s.test/products/p1</loc></url>"
                                 "<url><loc>https://s.test/products/p2</loc></url></urlset>"),
                     "/products/p2": (200, {}, HOME)})
    plan = plan_crawl(c, "https://s.test/", 10)
    list(crawl(c, plan, 0))
    assert "https://s.test/products/p1" not in calls
    assert plan.skipped_by_robots == 1


def test_redirect_into_a_disallowed_path_is_not_followed():
    c, calls = site({"/robots.txt": (200, {}, "User-agent: *\nDisallow: /private\n"),
                     "/old": (301, {"location": "/private/x"}, "")})
    res = c.fetch("https://s.test/old", c.fetch_robots("https://s.test/"))
    assert res.robots_blocked and "https://s.test/private/x" not in calls


def test_crawl_delay_from_robots_is_honoured():
    slept = []
    c, _ = site({"/robots.txt": (200, {}, "User-agent: *\nCrawl-delay: 3\nSitemap: https://s.test/sm.xml\n"),
                 "/": (200, {}, HOME),
                 "/sm.xml": (200, {}, "<urlset><url><loc>https://s.test/products/a</loc></url></urlset>"),
                 "/products/a": (200, {}, HOME)})
    c.sleep = slept.append
    plan = plan_crawl(c, "https://s.test/", 5)
    list(crawl(c, plan, 0.6))
    assert 3.0 in slept


@pytest.mark.parametrize("status, headers, body", [
    (403, {}, "<title>Just a moment...</title><div id='cf-chl'>"),
    (503, {}, "<div class='g-recaptcha'></div>"),
    (429, {}, "slow down"),
    (403, {"cf-mitigated": "challenge"}, ""),
])
def test_bot_protection_is_detected(status, headers, body):
    assert is_bot_challenge(status, headers, body.encode())


def test_plain_403_is_not_mistaken_for_protection():
    assert not is_bot_challenge(403, {}, b"<h1>Forbidden</h1>")


def test_crawl_stops_at_first_bot_protection_and_never_retries_it():
    c, calls = site({"/robots.txt": (200, {}, "Sitemap: https://s.test/sm.xml\n"),
                     "/": (200, {}, HOME),
                     "/sm.xml": (200, {}, "<urlset>" + "".join(
                         f"<url><loc>https://s.test/products/p{i}</loc></url>" for i in range(5))
                         + "</urlset>"),
                     "/products/p0": (429, {}, "rate limited")})
    plan = plan_crawl(c, "https://s.test/", 10)
    results = list(crawl(c, plan, 0))
    assert results[-1].blocked_by_bot_protection
    assert calls.count("https://s.test/products/p0") == 1
    assert not any(u.endswith(("p1", "p2", "p3", "p4")) for u in calls)


def test_protected_home_page_raises_bot_protection():
    c, _ = site({"/": (403, {"cf-mitigated": "challenge"}, "")})
    with pytest.raises(BotProtection):
        plan_crawl(c, "https://s.test/", 5)


def test_arabic_alternates_get_a_share_of_the_budget():
    en = ('<html lang="en"><head><link rel="alternate" hreflang="ar" href="https://s.test/ar{p}">'
          '</head><body>x</body></html>')
    routes = {"/robots.txt": (200, {}, "Sitemap: https://s.test/sm.xml\n"),
              "/": (200, {}, en.format(p="")),
              "/sm.xml": (200, {}, "<urlset>" + "".join(
                  f"<url><loc>https://s.test/products/p{i}</loc></url>" for i in range(20))
                  + "</urlset>")}
    routes.update({f"/products/p{i}": (200, {}, en.format(p=f"/products/p{i}")) for i in range(20)})
    routes.update({f"/ar/products/p{i}": (200, {}, "<html lang='ar'></html>") for i in range(20)})
    routes["/ar"] = (200, {}, "<html lang='ar'></html>")
    c, _ = site(routes)
    plan = plan_crawl(c, "https://s.test/", 10)
    assert plan.alt_lang == "ar" and plan.alt_budget == 3 and len(plan.urls) == 7
    fetched = [r.url for r in crawl(c, plan, 0)]
    assert len(fetched) == 10 and sum("/ar" in u for u in fetched) == 3


# ------------------------------------------------------------- catalogue
def test_catalog_reads_productgroup_offers_and_arabic_signals():
    html = """<html lang="ar" dir="rtl"><head><title>شورت جيم</title>
      <link rel="canonical" href="https://s.test/products/a">
      <link rel="alternate" hreflang="en" href="https://s.test/en/products/a">
      <script type="application/ld+json">{"@type":"ProductGroup","name":"x","hasVariant":[
        {"@type":"Product","offers":{"price":"450.00","priceCurrency":"EGP",
         "availability":"https://schema.org/InStock"}}]}</script></head>
      <body><h1>شورت</h1><p>شورت رياضي مريح للجيم</p><img src=a.jpg></body></html>"""
    page, facts = catalog_page("https://s.test/products/a", None, {}, html, "shopify")
    f = {x["key"]: x for x in facts}
    assert page["page_type"] == "product" and page["canonical_self"] is True
    assert page["dir"] == "rtl" and page["arabic_share"] > Decimal("0.9")
    assert f["product.price"]["value_num"] == Decimal("450.00") and f["product.price"]["unit"] == "EGP"
    assert f["schema.product.has_offers"]["value_num"] == 1
    assert f["img.missing_alt"]["value_num"] == 1
    assert any(x["key"] == "hreflang" for x in facts)


def test_x_robots_tag_header_counts_as_noindex():
    page, _ = catalog_page("https://s.test/a", None, {"x-robots-tag": "noindex"}, "<html></html>", "custom")
    assert page["noindex"] is True


# ------------------------------------------------------------- AI visibility
def test_arabic_normalisation_matches_spelling_variants():
    assert normalize_ar("مَتْجَرُ تَمْرٍ") == normalize_ar("متجر تمر")
    assert normalize_ar("أفضل إختيار") == normalize_ar("افضل اختيار")


def test_score_answer_mentions_and_cited_domain():
    s = score_answer("أنصح بمتجر تمر، تجده على https://www.tamr.test/products وأيضًا noon.com",
                     ["متجر تمر"], "tamr.test")
    assert s["brand_mentioned"] and s["brand_cited_domain"]
    assert s["domains_seen"] == ["noon.com", "tamr.test"]


def test_generic_word_does_not_match_without_brand_term():
    s = score_answer("SAP is enterprise software", ["SAP Fitwear", "sapfitwear"], "sapfitwear.com")
    assert not s["brand_mentioned"]


def test_two_level_public_suffix_is_kept():
    assert domains_in("see shop.example.com.eg now") == ["example.com.eg"]


def test_default_questions_are_three_non_brand_two_brand_in_dialect():
    qs = default_questions(dialect="saudi", brand="تمر", category="تمور", product="تمر سكري",
                           city="الرياض")
    assert [q["is_brand"] for q in qs] == [False, False, False, True, True]
    assert "وين" in qs[1]["question_text"]


# ------------------------------------------------------------- report
ROW = {"key": "k", "value_num": Decimal("28"), "value_text": None, "unit": None,
       "source_table": "pages", "source_id": "run:x", "method": "sql_aggregate"}


def test_evidence_quotes_are_exempt_but_plain_variables_are_not():
    ok = build_report("<p>{{ ev(t) }} {{num:k}}</p>", [ROW], context={"t": "Leggings 2-pack 2026"})
    assert "2026" in ok
    with pytest.raises(BuildError) as e:
        build_report("<p>{{ t }} {{num:k}}</p>", [ROW], context={"t": "2026"})
    assert e.value.code == "unbound_placeholder"


def test_numbers_inside_css_are_not_report_numbers():
    out = build_report("<style>h1{font-size:28px}</style><p>{{num:k}}</p>", [ROW])
    assert "28px" in out


def test_not_measured_renders_in_arabic():
    row = {**ROW, "value_num": None, "value_text": "not_measured", "method": "x:not_measured"}
    assert "لم نقِس" in build_report("<p>{{num:k}}</p>", [row])


def test_arabic_digits_option():
    out = build_report("<p>{{num:k}}</p>", [{**ROW, "value_num": Decimal("1250"), "unit": "%"}],
                       digits="arab")
    assert "١٬٢٥٠٪" in out


# ------------------------------------------------------------- state table
@pytest.mark.parametrize("src, dst", [("queued", "generating"), ("delivered", "measuring"),
                                      ("ready_for_review", "canceled"), ("canceled", "queued"),
                                      ("measuring", "ready_for_review")])
def test_illegal_transitions_are_not_in_the_table(src, dst):
    assert not run_state.allowed(src, dst)


def test_every_active_state_can_fail_or_be_canceled():
    for s in ("queued", "measuring", "awaiting_evidence", "generating"):
        assert run_state.allowed(s, "failed") and run_state.allowed(s, "canceled")
    assert run_state.IllegalTransition("a", "b").status == 409


# ---------------------------------------------------- shared-host scoping (D-054)
def test_in_scope_keeps_one_store_on_a_shared_host():
    from seo_core.crawl import in_scope
    base = "https://salla.sa/baytaltmar.com"
    assert in_scope("https://salla.sa/baytaltmar.com", base)
    assert in_scope("https://salla.sa/baytaltmar.com/x/p123", base)
    assert not in_scope("https://salla.sa/other-store/x/p9", base)
    assert not in_scope("https://salla.sa/baytaltmar.com-evil/p1", base)
    assert in_scope("https://www.s.test/anything", "https://s.test/")


def test_page_type_strips_store_prefix():
    from seo_core.platform import page_type, stratified_sample
    base = "https://salla.sa/baytaltmar.com/"
    assert page_type("https://salla.sa/baytaltmar.com/", "salla", scope=base) == "home"
    assert page_type("https://salla.sa/baytaltmar.com/تمر/p1234", "salla", scope=base) == "product"
    assert page_type("https://salla.sa/baytaltmar.com/-/c55", "salla", scope=base) == "category"
    picked = stratified_sample([base + "a/p1", base + "-/c2"], "salla", 5, base)
    assert picked[0] == base


def test_internal_links_on_shared_host_exclude_other_stores():
    from seo_core.crawl import internal_links
    html = ('<a href="/baytaltmar.com/a/p1">a</a><a href="/other/b/p2">b</a>'
            '<a href="https://salla.sa/baytaltmar.com/-/c3">c</a>')
    links = internal_links(html, "https://salla.sa/baytaltmar.com/")
    assert links == ["https://salla.sa/baytaltmar.com/a/p1", "https://salla.sa/baytaltmar.com/-/c3"]


def test_citation_on_shared_platform_host_needs_the_store_itself():
    other = "جرّب https://other.zid.store/products/x أو salla.sa/other-shop"
    assert not score_answer(other, ["أسطورة البن"], "qharft.zid.store")["brand_cited_domain"]
    assert not score_answer(other, ["بيت التمر"], "salla.sa/baytaltmar.com")["brand_cited_domain"]
    own = "متجرهم https://qharft.zid.store/products/abc و https://salla.sa/baytaltmar.com/تمور/c1"
    assert score_answer(own, [], "qharft.zid.store")["brand_cited_domain"]
    assert score_answer(own, [], "salla.sa/baytaltmar.com")["brand_cited_domain"]
    assert score_answer("tamr.test/x", [], "www.tamr.test")["brand_cited_domain"]


def test_home_with_and_without_slash_is_sampled_once():
    from seo_core.platform import stratified_sample
    home = "https://salla.sa/shop"
    picked = stratified_sample([home + "/", home, home + "/x/p1"], "salla", 10, home)
    assert picked == [home, home + "/x/p1"]


def test_canonical_identity_ignores_percent_encoding_but_not_query():
    from seo_core.catalog import same_url
    enc = "https://qharft.zid.store/categories/1/%D8%B2%D8%B9%D9%81%D8%B1%D8%A7%D9%86"
    assert same_url(enc, "https://qharft.zid.store/categories/1/زعفران")
    assert same_url("https://S.test/a#x", "https://s.test/a")
    assert not same_url("https://salla.sa/s/x/p1?lang=ar", "https://salla.sa/s/x/p1")
    assert not same_url("https://s.test/a/", "https://s.test/a")


def test_default_questions_read_right_with_feminine_products():
    for dialect in ("saudi", "egyptian", "msa"):
        qs = default_questions(dialect=dialect, brand="أسطورة البن", category="محامص قهوة",
                               product="قهوة سعودية", city="الرياض")
        text = " ".join(q["question_text"] for q in qs)
        assert "قهوة سعودية المناسب" not in text and "قهوة سعودية مناسب" not in text
        assert all("{" not in q["question_text"] for q in qs)
