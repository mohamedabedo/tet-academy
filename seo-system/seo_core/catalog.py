"""Catalogue: one fetched page -> `pages` columns + `page_facts` rows.

Pure function of (url, final_url, headers, html, platform). Every fact carries
the method that produced it, so a number built from it can name its source.
Arabic-market checks (D-037): lang/dir, hreflang alternates, Arabic share of
server-rendered text.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import unquote, urljoin, urlparse

from selectolax.lexbor import LexborHTMLParser

from seo_core.crawl import clean_url, in_scope, same_site
from seo_core.platform import page_type

_ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿ]")
_LETTER = re.compile(r"[^\W\d_]", re.U)
_WORD = re.compile(r"[^\s]+")
_SPA_ROOTS = ("#root", "#__next", "#app", "#__nuxt")


def _attr(node, name):
    return (node.attributes.get(name) or "").strip() if node is not None else ""


def visible_text(tree: LexborHTMLParser) -> str:
    for sel in ("script", "style", "noscript", "template", "svg"):
        for n in tree.css(sel):
            n.decompose()
    body = tree.body
    return body.text(separator=" ", strip=True) if body is not None else ""


def text_stats(text: str) -> tuple[int, Decimal | None]:
    words = len(_WORD.findall(text))
    letters = _LETTER.findall(text)
    if not letters:
        return words, None
    share = Decimal(sum(1 for c in letters if _ARABIC.match(c))) / Decimal(len(letters))
    return words, share.quantize(Decimal("0.001"))


def same_url(a: str, b: str) -> bool:
    """URL identity for canonical checks (D-056): percent-encoding and host case
    do not matter (an Arabic slug and its %D8.. form are one URL); scheme, path,
    trailing slash and query do (``?lang=ar`` is a different URL)."""
    def norm(u: str) -> tuple:
        p = urlparse(clean_url(u))
        return (p.scheme.lower(), (p.hostname or "").lower(), p.port,
                unquote(p.path or "/"), unquote(p.query))
    return norm(a) == norm(b)


def link_counts(tree: LexborHTMLParser, page_url: str,
                scope: str | None = None) -> tuple[int, int, list[str]]:
    internal, external, targets = 0, 0, []
    for a in tree.css("a[href]"):
        href = _attr(a, "href")
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        u = clean_url(urljoin(page_url, href))
        if not u.startswith("http"):
            continue
        if in_scope(u, scope) if scope else same_site(u, page_url):
            internal += 1
            targets.append(u)
        else:
            external += 1
    return internal, external, targets


def _jsonld(tree) -> tuple[list[dict], bool]:
    items, error = [], False
    for s in tree.css('script[type="application/ld+json"]'):
        raw = s.text() or ""
        try:
            data = json.loads(raw)
        except ValueError:
            error = True
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            d = stack.pop()
            if isinstance(d, dict):
                items.append(d)
                g = d.get("@graph")
                if isinstance(g, list):
                    stack += g
    return items, error


def _types(items) -> list[str]:
    out = []
    for d in items:
        t = d.get("@type")
        out += t if isinstance(t, list) else [t] if t else []
    return sorted({str(t) for t in out})


def _num(v):
    try:
        return Decimal(str(v).replace(",", "")) if v not in (None, "") else None
    except InvalidOperation:
        return None


def catalog_page(url: str, final_url: str | None, headers: dict[str, str], html: str,
                 platform: str, scope: str | None = None) -> tuple[dict, list[dict]]:
    """`scope` is the site's base URL (D-054): links and page type are judged
    against the store's own path on a shared host."""
    page_url = final_url or url
    tree = LexborHTMLParser(html)
    facts: list[dict] = []

    def fact(key, *, text=None, num=None, unit=None, method="css_selector"):
        facts.append({"key": key, "value_text": text, "value_num": num, "unit": unit,
                      "method": method})

    html_el = tree.css_first("html")
    title_el = tree.css_first("title")
    title = title_el.text(strip=True) if title_el else None
    desc = _attr(tree.css_first('meta[name="description" i]'), "content") or None
    canonical_raw = _attr(tree.css_first('link[rel="canonical" i]'), "href")
    canonical = clean_url(urljoin(page_url, canonical_raw)) if canonical_raw else None
    meta_robots = _attr(tree.css_first('meta[name="robots" i]'), "content").lower() or None
    x_robots = (headers.get("x-robots-tag") or "").lower()
    noindex = "noindex" in (meta_robots or "") or "noindex" in x_robots

    items, jsonld_error = _jsonld(tree)
    types = _types(items)

    for link in tree.css('link[rel="alternate" i][hreflang]'):
        fact("hreflang", text=f'{_attr(link, "hreflang").lower()} {urljoin(page_url, _attr(link, "href"))}')
    for prop in ("og:title", "og:description", "og:image"):
        if tree.css_first(f'meta[property="{prop}"]') is None:
            fact(f"og.missing.{prop[3:]}", num=Decimal(1))
    imgs = tree.css("img")
    fact("img.count", num=Decimal(len(imgs)))
    fact("img.missing_alt", num=Decimal(sum(1 for i in imgs if not _attr(i, "alt"))))

    product_nodes = [d for d in items if {"Product", "ProductGroup"} & set(
        d.get("@type") if isinstance(d.get("@type"), list) else [d.get("@type")])]
    # A ProductGroup's own variants are also Product nodes; judge the top-level item.
    top = [d for d in product_nodes if "ProductGroup" in str(d.get("@type"))] or product_nodes[:1]
    for d in top:
        offers = d.get("offers") or {}
        if not offers and isinstance(d.get("hasVariant"), list) and d["hasVariant"]:
            offers = (d["hasVariant"][0] or {}).get("offers") or {}
        offers = offers[0] if isinstance(offers, list) and offers else offers
        if isinstance(offers, dict):
            price = _num(offers.get("price") or offers.get("lowPrice"))
            cur = offers.get("priceCurrency")
            if price is not None:
                fact("product.price", num=price, unit=cur, method="jsonld_parse")
            if offers.get("availability"):
                fact("product.availability",
                     text=str(offers["availability"]).rsplit("/", 1)[-1], method="jsonld_parse")
        fact("schema.product.type", text=str(d.get("@type")), method="jsonld_parse")
        fact("schema.product.has_offers", num=Decimal(1 if offers else 0), method="jsonld_parse")
        fact("schema.product.has_reviews",
             num=Decimal(1 if d.get("aggregateRating") or d.get("review") else 0),
             method="jsonld_parse")
        fact("schema.product.has_brand", num=Decimal(1 if d.get("brand") else 0),
             method="jsonld_parse")

    has_spa_root = any((n := tree.css_first(sel)) is not None and not n.text(strip=True)
                       for sel in _SPA_ROOTS)
    has_nav = tree.css_first("nav") is not None
    internal, external, _ = link_counts(tree, page_url, scope)
    text = visible_text(tree)                      # destructive: after all selectors
    words, arabic_share = text_stats(text)
    if has_spa_root:
        fact("render.spa_root_empty", num=Decimal(1), method="css_selector")
    if not has_nav:
        fact("render.no_nav", num=Decimal(1), method="css_selector")

    page = {
        "page_type": page_type(page_url, platform, types, scope=scope),
        "lang": _attr(html_el, "lang") or None,
        "dir": _attr(html_el, "dir") or None,
        "title": title, "title_len": len(title) if title is not None else None,
        "meta_description": desc, "desc_len": len(desc) if desc is not None else None,
        "h1_count": len(tree.css("h1")), "h2_count": len(tree.css("h2")),
        "canonical": canonical,
        "canonical_self": same_url(canonical, page_url) if canonical else None,
        "meta_robots": meta_robots or (x_robots or None), "noindex": noindex,
        "viewport": tree.css_first('meta[name="viewport" i]') is not None,
        "jsonld_types": types, "jsonld_error": jsonld_error,
        "internal_links": internal, "external_links": external,
        "words_server": words, "arabic_share": arabic_share,
    }
    return page, facts


def needs_render(page: dict, facts: list[dict]) -> bool:
    """Server-side signals that the page may depend on JavaScript (blueprint 9.1)."""
    keys = {f["key"] for f in facts}
    return ("render.spa_root_empty" in keys or "render.no_nav" in keys
            or (page.get("words_server") or 0) < 150 or (page.get("internal_links") or 0) < 10)


def site_host(url: str) -> str:
    return urlparse(url).netloc
