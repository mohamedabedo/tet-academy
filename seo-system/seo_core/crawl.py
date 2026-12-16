"""Polite crawler (blueprint 1, 9.2; D-023).

* robots.txt is parsed with Protego (Google's matching rules: longest match
  wins, wildcards, Allow overrides). 4xx robots -> everything allowed;
  5xx / unreachable robots -> SiteUnreachable (Google treats it as full disallow).
* `Content-Signal: search=no` in robots.txt is a disallow.
* Crawl-delay is honoured when larger than the policy delay.
* Every redirect hop is checked against robots before it is followed.
* Bot protection (challenge pages, captchas, 429) stops the whole crawl at
  once. Nothing tries to get past it; the page is recorded as blocked and
  everything depending on unfetched pages is "not measured".
"""
from __future__ import annotations

import gzip
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Callable, Iterator
from urllib.parse import urljoin, urldefrag, urlparse

import httpx
from protego import Protego

from seo_core.platform import detect_platform, stratified_sample

MAX_HTML_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 5
MAX_SITEMAP_FILES = 25
MAX_SITEMAP_URLS = 20000
_CHALLENGE_MARKERS = (
    "cf-chl", "challenge-platform", "cf_chl_opt", "just a moment...", "attention required!",
    "g-recaptcha", "h-captcha", "hcaptcha.com", "captcha-delivery", "px-captcha",
    "_incapsula_resource", "ddos-guard",
)


class CrawlError(Exception):
    code = "stage_failed"
    retryable = True


class SiteUnreachable(CrawlError):
    code = "site_unreachable"


class RobotsDisallow(CrawlError):
    code = "robots_disallow"
    retryable = False


@dataclass
class Robots:
    parser: Protego | None
    user_agent: str
    crawl_delay: float | None = None
    sitemaps: list[str] = field(default_factory=list)
    content_signal: dict[str, str] = field(default_factory=dict)
    status: int | None = None

    def allowed(self, url: str) -> bool:
        if self.content_signal.get("search") == "no":
            return False
        return True if self.parser is None else self.parser.can_fetch(url, self.user_agent)


@dataclass
class FetchResult:
    url: str
    final_url: str | None = None
    status: int | None = None
    redirect_chain: list[dict] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    ttfb_ms: int | None = None
    bytes_html: int | None = None
    blocked_by_bot_protection: bool = False
    robots_blocked: bool = False
    error: str | None = None

    @property
    def html(self) -> str:
        return self.body.decode("utf-8", errors="replace")


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def _host(url: str) -> str:
    h = (urlparse(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def same_site(a: str, b: str) -> bool:
    return _host(a) == _host(b)


def scope_prefix(base_url: str) -> str:
    """Path prefix a site lives under. "/" for a site that owns its host; "/store-slug/"
    for a store hosted under a path of a shared host (salla.sa/<store>, D-054)."""
    path = urlparse(base_url).path or "/"
    return path if path.endswith("/") else path + "/"


def in_scope(url: str, base_url: str) -> bool:
    """Same host and inside the site's path prefix, so a crawl of one store on a
    shared host never wanders into another merchant's store."""
    if not same_site(url, base_url):
        return False
    prefix = scope_prefix(base_url)
    if prefix == "/":
        return True
    path = urlparse(url).path or "/"
    return path == prefix.rstrip("/") or path.startswith(prefix)


def clean_url(url: str) -> str:
    return urldefrag(url)[0]


def is_bot_challenge(status: int | None, headers: dict[str, str], body: bytes) -> bool:
    if status == 429:
        return True
    if headers.get("cf-mitigated", "").lower() == "challenge":
        return True
    if status in (403, 503):
        head = body[:20000].decode("utf-8", errors="ignore").lower()
        return any(m in head for m in _CHALLENGE_MARKERS)
    return False


def parse_robots(text: str, user_agent: str, status: int | None = 200) -> Robots:
    parser = Protego.parse(text)
    signal: dict[str, str] = {}
    for line in text.splitlines():
        if line.lower().startswith("content-signal:"):
            for part in line.split(":", 1)[1].split(","):
                if "=" in part:
                    k, v = part.split("=", 1)
                    signal[k.strip().lower()] = v.strip().lower()
    delay = parser.crawl_delay(user_agent)
    return Robots(parser, user_agent, float(delay) if delay else None,
                  list(parser.sitemaps), signal, status)


class Crawler:
    def __init__(self, user_agent: str, *, timeout: float = 20.0,
                 client: httpx.Client | None = None, sleep: Callable[[float], None] = time.sleep):
        self.ua = user_agent
        self.client = client or httpx.Client(
            timeout=timeout, headers={"User-Agent": user_agent,
                                      "Accept-Language": "ar,en;q=0.8"},
            follow_redirects=False)
        self.sleep = sleep

    # ----------------------------------------------------------- robots
    def fetch_robots(self, base_url: str) -> Robots:
        url = urljoin(_origin(base_url) + "/", "/robots.txt")
        try:
            r = self.client.get(url, follow_redirects=True)
        except httpx.HTTPError as e:
            raise SiteUnreachable(f"robots.txt unreachable: {e}") from e
        if is_bot_challenge(r.status_code, dict(r.headers), r.content):
            raise BotProtection(url, r.status_code)
        if r.status_code >= 500:
            raise SiteUnreachable(f"robots.txt returned {r.status_code}")
        if r.status_code >= 400:
            return Robots(None, self.ua, None, [], {}, r.status_code)
        return parse_robots(r.text, self.ua, r.status_code)

    # ----------------------------------------------------------- fetch
    def fetch(self, url: str, robots: Robots) -> FetchResult:
        res = FetchResult(url=url)
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            if not robots.allowed(current):
                res.robots_blocked = True
                res.final_url = current
                return res
            t0 = time.perf_counter()
            try:
                with self.client.stream("GET", current) as r:
                    ttfb = int((time.perf_counter() - t0) * 1000)
                    body = b""
                    for chunk in r.iter_bytes():
                        body += chunk
                        if len(body) > MAX_HTML_BYTES:
                            break
                    headers = {k.lower(): v for k, v in r.headers.items()}
            except httpx.HTTPError as e:
                res.error = f"{type(e).__name__}: {e}"
                return res
            if r.is_redirect and "location" in headers:
                res.redirect_chain.append({"url": current, "status": r.status_code})
                current = clean_url(urljoin(current, headers["location"]))
                continue
            res.final_url, res.status, res.headers = current, r.status_code, headers
            res.body, res.ttfb_ms, res.bytes_html = body, ttfb, len(body)
            res.blocked_by_bot_protection = is_bot_challenge(r.status_code, headers, body)
            return res
        res.error = "too_many_redirects"
        return res

    # ----------------------------------------------------------- discovery
    def sitemap_urls(self, robots: Robots, base_url: str) -> list[str]:
        # A store on a shared host only reads sitemaps under its own path (D-054).
        listed = (list(robots.sitemaps) if scope_prefix(base_url) == "/"
                  else [u for u in robots.sitemaps if in_scope(u, base_url)])
        queue = listed or [urljoin(base_url, "sitemap.xml")]   # base_url ends with "/"
        seen, urls = set(), []
        while queue and len(seen) < MAX_SITEMAP_FILES and len(urls) < MAX_SITEMAP_URLS:
            sm = queue.pop(0)
            if sm in seen or not robots.allowed(sm):
                continue
            seen.add(sm)
            try:
                r = self.client.get(sm, follow_redirects=True)
            except httpx.HTTPError:
                continue
            if r.status_code != 200:
                continue
            data = r.content
            if sm.endswith(".gz") or data[:2] == b"\x1f\x8b":
                try:
                    data = gzip.decompress(data)
                except OSError:
                    continue
            try:
                root = ET.fromstring(data)
            except ET.ParseError:
                continue
            locs = [e.text.strip() for e in root.iter() if e.tag.endswith("loc") and e.text]
            if root.tag.endswith("sitemapindex"):
                queue += locs
            else:
                urls += [clean_url(u) for u in locs if in_scope(u, base_url)]
            self.sleep(0.2)
        return list(dict.fromkeys(urls))


class BotProtection(CrawlError):
    code = "bot_protection"
    retryable = False

    def __init__(self, url: str, status: int | None):
        super().__init__(f"bot protection at {url} (HTTP {status}); crawl stopped, not bypassed")
        self.url, self.status = url, status


@dataclass
class CrawlPlan:
    start_url: str
    canonical_base: str
    platform: str
    robots: Robots
    urls: list[str]
    skipped_by_robots: int
    home: FetchResult
    alt_lang: str | None = None        # e.g. "ar": the market-language alternate to sample
    alt_budget: int = 0


ALT_LANG_SHARE = 0.30
_HREFLANG = re.compile(r'<link[^>]+>', re.I)


def hreflang_alternates(html: str, base: str) -> dict[str, str]:
    out = {}
    for tag in _HREFLANG.findall(html):
        if "alternate" not in tag.lower() or "hreflang" not in tag.lower():
            continue
        lang = re.search(r'hreflang=["\']([^"\']+)', tag, re.I)
        href = re.search(r'href=["\']([^"\']+)', tag, re.I)
        if lang and href:
            out[lang.group(1).lower()] = clean_url(urljoin(base, href.group(1)))
    return out


def alt_language(home_html: str, wanted: tuple[str, ...]) -> str | None:
    """The first hreflang in `wanted` (e.g. ar, ar-eg) the site declares, unless it is the
    language the home page itself is in."""
    alts = hreflang_alternates(home_html, "http://x/")
    own = (re.search(r'<html[^>]*\blang=["\']([^"\']+)', home_html, re.I) or [None, ""])[1].lower()
    for lang in alts:
        if lang.split("-")[0] in wanted and not own.startswith(lang.split("-")[0]):
            return lang
    return None


def plan_crawl(crawler: Crawler, base_url: str, max_pages: int,
               alt_langs: tuple[str, ...] = ("ar",)) -> CrawlPlan:
    """Resolve the canonical host, read robots, fetch home, pick a stratified sample."""
    robots = crawler.fetch_robots(base_url)
    if not robots.allowed(base_url):
        raise RobotsDisallow(f"robots.txt disallows {base_url} for {crawler.ua}")
    home = crawler.fetch(base_url, robots)
    if home.robots_blocked:
        raise RobotsDisallow(f"robots.txt disallows the redirect target {home.final_url}")
    if home.blocked_by_bot_protection:
        raise BotProtection(base_url, home.status)
    if home.error or home.status is None or home.status >= 500:
        raise SiteUnreachable(home.error or f"home page returned {home.status}")
    final = home.final_url or base_url
    prefix = scope_prefix(base_url)
    if prefix != "/" and not in_scope(final, _origin(final) + prefix):
        prefix = "/"                       # moved off the shared host to its own domain
    canonical = _origin(final) + prefix
    if _origin(canonical) != _origin(base_url):        # e.g. www -> apex
        robots = crawler.fetch_robots(canonical)
    platform = detect_platform(home.html)
    candidates = crawler.sitemap_urls(robots, canonical)
    if not candidates:
        candidates = internal_links(home.html, canonical)
    allowed = [u for u in candidates if robots.allowed(u)]
    # Bilingual store: reserve ALT_LANG_SHARE of the budget for the market-language
    # versions (hreflang alternates) of the pages we sample (D-042).
    alt = alt_language(home.html, alt_langs)
    alt_budget = int(max_pages * ALT_LANG_SHARE) if alt else 0
    home_url = clean_url(home.final_url or base_url)   # first URL = the page already fetched
    urls = stratified_sample(allowed, platform, max_pages - alt_budget, home_url)
    return CrawlPlan(base_url, canonical, platform, robots, urls,
                     len(candidates) - len(allowed), home, alt, alt_budget)


_HREF = re.compile(r'href=["\']([^"\'#]+)', re.I)


def internal_links(html: str, base: str) -> list[str]:
    out = []
    for href in _HREF.findall(html):
        u = clean_url(urljoin(base, href.strip()))
        if u.startswith("http") and in_scope(u, base):
            out.append(u)
    return list(dict.fromkeys(out))


def crawl(crawler: Crawler, plan: CrawlPlan, delay_s: float) -> Iterator[FetchResult]:
    """Yield one FetchResult per planned URL, then the market-language alternates
    of those pages (up to plan.alt_budget). Stops at the first bot protection."""
    delay = max(delay_s, plan.robots.crawl_delay or 0)
    alternates: list[str] = []
    done: set[str] = set()
    for i, url in enumerate(plan.urls):
        if i == 0 and clean_url(url) == clean_url(plan.home.final_url or ""):
            res = plan.home
        else:
            if i:
                crawler.sleep(delay)
            res = crawler.fetch(url, plan.robots)
        done.add(clean_url(res.final_url or url))
        yield res
        if res.blocked_by_bot_protection:
            return
        if plan.alt_lang and res.status == 200:
            alt = hreflang_alternates(res.html, res.final_url or url).get(plan.alt_lang)
            if alt and in_scope(alt, plan.canonical_base) and plan.robots.allowed(alt):
                alternates.append(alt)
    for url in [u for u in dict.fromkeys(alternates) if u not in done][: plan.alt_budget]:
        crawler.sleep(delay)
        res = crawler.fetch(url, plan.robots)
        yield res
        if res.blocked_by_bot_protection:
            return
