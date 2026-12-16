"""Platform detection and page-type rules (D-037).

Page type drives the crawl sample (a 60-page audit must see categories and
products, not 60 blog posts) and which checks apply (Product schema on
product pages). Rules are URL-pattern first, JSON-LD second.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

PLATFORM_MARKERS = {
    "shopify": ("cdn.shopify.com", "Shopify.theme", "/cdn/shop/"),
    "salla": ("cdn.salla.sa", "salla.network", "salla-"),
    "zid": ("zid.store", "zidcdn", "media.zid.store"),
    "woocommerce": ("woocommerce", "wp-content/plugins/woocommerce"),
}

# (page_type, regex on the URL path), first match wins, per platform.
_RULES = {
    "shopify": [("product", r"/products/[^/]+/?$"), ("category", r"/collections/[^/]+/?$"),
                ("blog", r"/blogs/"), ("static", r"/pages/")],
    "salla": [("product", r"/p\d+/?$|/[^/]+/p\d+"), ("category", r"/c\d+/?$|/[^/]+/c\d+"),
              ("blog", r"/blog"), ("static", r"/(page|pages)/|/page-\d+/?$")],
    "zid": [("product", r"/products/"), ("category", r"/categories/"), ("blog", r"/blog"),
            ("static", r"/pages/")],
    "woocommerce": [("product", r"/product/"), ("category", r"/product-category/"),
                    ("blog", r"/blog/|/\d{4}/\d{2}/"), ("static", r"/(about|contact|privacy)")],
    "custom": [("product", r"/products?/"), ("category", r"/(collections?|categor(y|ies))/"),
               ("blog", r"/(blog|blogs|articles?)/"), ("static", r"/pages?/")],
}

# Share of the crawl budget per page type; leftovers flow to the largest pool.
SAMPLE_SHARE = {"home": 0.0, "category": 0.30, "product": 0.45, "blog": 0.10, "static": 0.10,
                "other": 0.05}


def detect_platform(html: str) -> str:
    for name, markers in PLATFORM_MARKERS.items():
        if any(m in html for m in markers):
            return name
    return "custom"


def page_type(url: str, platform: str, jsonld_types: list[str] | None = None,
              scope: str | None = None) -> str:
    """`scope` is the site's base URL; a store under a path of a shared host
    (salla.sa/<store>/) is classified on the path after that prefix."""
    path = urlparse(url).path or "/"
    if scope:
        prefix = (urlparse(scope).path or "/").rstrip("/")
        if prefix and (path == prefix or path.startswith(prefix + "/")):
            path = path[len(prefix):] or "/"
    # localized prefix such as /ar/ or /en-eg/
    bare = re.sub(r"^/[a-z]{2}(-[a-z]{2})?(?=/|$)", "", path, flags=re.I) or "/"
    if bare in ("", "/"):
        return "home"
    for kind, rx in _RULES.get(platform, _RULES["custom"]):
        if re.search(rx, bare, re.I):
            return kind
    types = set(jsonld_types or [])
    if {"Product", "ProductGroup"} & types:
        return "product"
    if types & {"CollectionPage", "ItemList"}:
        return "category"
    if types & {"Article", "BlogPosting", "NewsArticle"}:
        return "blog"
    return "other"


def stratified_sample(urls: list[str], platform: str, budget: int, home: str) -> list[str]:
    """Pick up to `budget` URLs: the home page first, then each type's share."""
    # "/store" and "/store/" are the same home page: never spend budget on both (D-054).
    home_key = home.rstrip("/")
    urls = [u for u in urls if u.rstrip("/") != home_key]
    pools: dict[str, list[str]] = {}
    for u in dict.fromkeys(urls):
        pools.setdefault(page_type(u, platform, scope=home), []).append(u)
    chosen = [home]
    remaining = budget - 1
    quotas = {k: int(remaining * share) for k, share in SAMPLE_SHARE.items()}
    for kind, quota in quotas.items():
        chosen += [u for u in pools.get(kind, [])[:quota] if u not in chosen]
    leftovers = [u for kind in sorted(pools, key=lambda k: -len(pools[k]))
                 for u in pools[kind] if u not in chosen]
    chosen += leftovers[: max(0, budget - len(chosen))]
    return chosen[:budget]
