"""Render gap: server HTML vs JS-rendered DOM (blueprint 9.1).

The renderer service returns the rendered HTML plus network counters; this
module turns both sides into comparable measurements with the SAME text and
link functions the catalogue uses, so the gap is never an artefact of two
different counting methods.
"""
from __future__ import annotations

from selectolax.lexbor import LexborHTMLParser

from seo_core.catalog import link_counts, text_stats, visible_text


def measure_side(html: str, url: str) -> tuple[int, int]:
    tree = LexborHTMLParser(html)
    internal, _, _ = link_counts(tree, url)
    words, _ = text_stats(visible_text(tree))
    return words, internal


def render_gap(url: str, server_html: str, rendered: dict) -> dict:
    """rendered = {"html", "requests", "bytes", "bytes_note"} from the renderer."""
    s_words, s_links = measure_side(server_html, url)
    r_words, r_links = measure_side(rendered["html"], url)
    return {
        "server_words": s_words, "rendered_words": r_words,
        "server_internal_links": s_links, "rendered_internal_links": r_links,
        "requests": rendered.get("requests"),
        "bytes_measurable": rendered.get("bytes"),
        "bytes_note": rendered.get("bytes_note"),
    }
