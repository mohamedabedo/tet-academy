"""AI visibility: default question sets and string_match_v1 scoring (D-006, D-029).

Scoring is deterministic string matching on captured answers. It never
estimates a rank; results are reported as "mentioned in X of N".
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

SCORER = "string_match_v1"
DEFAULT_ENGINES = ["chatgpt", "gemini", "google_ai_overview"]

_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")  # + tatweel
_URL = re.compile(r"https?://[^\s)\]>\"'،]+|(?<![@\w])(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s)\]>\"'،]*)?",
                  re.I)
_SPACE = re.compile(r"\s+")


def normalize_ar(text: str) -> str:
    t = _DIACRITICS.sub("", text or "")
    t = (t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
          .replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي"))
    return _SPACE.sub(" ", t).casefold().strip()


# Platform hosts shared by many merchants (D-055): a mention of zid.store or
# salla.sa is not a citation of one particular store, so the store's own
# subdomain (and, on salla.sa, its path) must match.
SHARED_PLATFORM_HOSTS = ("zid.store", "salla.sa", "salla.store", "myshopify.com")


def registrable(host: str) -> str:
    host = host.lower().strip(".")
    host = host[4:] if host.startswith("www.") else host
    for shared in SHARED_PLATFORM_HOSTS:
        if host == shared or host.endswith("." + shared):
            return host
    parts = host.split(".")
    # keep three labels for common two-part public suffixes (com.eg, com.sa, co.uk ...)
    if len(parts) >= 3 and parts[-2] in {"com", "co", "net", "org", "gov", "edu"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def domains_in(text: str) -> list[str]:
    out = []
    for m in _URL.findall(text or ""):
        host = urlparse(m if "://" in m else "http://" + m).hostname
        if host and "." in host:
            out.append(registrable(host))
    return sorted(set(out))


def _split(url: str) -> tuple[str, str]:
    p = urlparse(url if "://" in url else "http://" + url)
    return registrable(p.hostname or ""), (p.path or "/").rstrip("/")


def cites_brand(answer_text: str, brand_domain: str | None) -> bool:
    """True when the answer links the brand's own site. For a store that lives
    under a path of a shared host (salla.sa/<store>) the path must match too."""
    if not brand_domain:
        return False
    host, prefix = _split(brand_domain)
    if not host:
        return False
    for m in _URL.findall(answer_text or ""):
        h, path = _split(m)
        if h == host and (not prefix or path == prefix or path.startswith(prefix + "/")):
            return True
    return False


def score_answer(answer_text: str, brand_terms: list[str], brand_domain: str | None) -> dict:
    norm = normalize_ar(answer_text)
    matched = [t for t in brand_terms if t and normalize_ar(t) in norm]
    seen = domains_in(answer_text)
    return {
        "brand_mentioned": bool(matched),
        "brand_terms_matched": matched,
        "brand_cited_domain": cites_brand(answer_text, brand_domain),
        "domains_seen": seen,
        "answer_words": len((answer_text or "").split()),
        "scored_by": SCORER,
    }


# --------------------------------------------------------------- default questions
# 3 non-brand (does the engine recommend you to a stranger?) + 2 brand.
# {product} and {category} can be masculine or feminine (تمر / قهوة), so no template
# puts an adjective or verb that must agree with them (D-062).
_TEMPLATES = {
    "saudi": [
        ("best_of", False, "وش أفضل متجر {category} في {city}؟"),
        ("where_to_buy", False, "وين أشتري {product} أونلاين في السعودية؟"),
        ("how_to", False, "وش لازم أعرف قبل ما أشتري {product}؟"),
        ("trust", True, "هل متجر {brand} موثوق؟"),
        ("shipping_returns", True, "كم مدة الشحن وسياسة الاسترجاع في {brand}؟"),
    ],
    "egyptian": [
        ("best_of", False, "إيه أحسن براند {category} في مصر؟"),
        ("where_to_buy", False, "أشتري {product} أونلاين منين في مصر؟"),
        ("how_to", False, "إيه اللي لازم أعرفه قبل ما أشتري {product}؟"),
        ("trust", True, "{brand} كويس ولا لأ؟ حد جربه؟"),
        ("shipping_returns", True, "الشحن والاسترجاع عند {brand} عامل إزاي؟"),
    ],
    "msa": [
        ("best_of", False, "ما أفضل متجر {category} في {city}؟"),
        ("where_to_buy", False, "من أين أشتري {product} عبر الإنترنت؟"),
        ("how_to", False, "ما الذي يجب معرفته قبل شراء {product}؟"),
        ("trust", True, "هل متجر {brand} موثوق؟"),
        ("shipping_returns", True, "ما سياسة الشحن والاسترجاع لدى {brand}؟"),
    ],
}


def default_questions(*, dialect: str, brand: str, category: str, product: str,
                      city: str) -> list[dict]:
    out = []
    for i, (intent, is_brand, tpl) in enumerate(_TEMPLATES.get(dialect, _TEMPLATES["msa"]), 1):
        out.append({"question_id": f"q{i}", "intent": intent, "is_brand": is_brand,
                    "question_text": tpl.format(brand=brand, category=category,
                                                product=product, city=city)})
    return out
