"""Versioned audit thresholds. Changing any value means bumping VERSION, so an
old report can always say which rule set produced it.

Arabic titles: Google truncates by pixel width (about 580-600 px). Arabic
glyphs are narrower on average than Latin capitals, so 60 characters is a
reasonable shared ceiling for both scripts; under 15 is too thin to rank.
"""
from __future__ import annotations

VERSION = "rules_v1"

TITLE_MIN = 15
TITLE_MAX = 60
DESC_MIN = 70
DESC_MAX = 160
RENDER_GAIN_RATIO = 1.2       # rendered/server above this means JS adds real content
RENDER_SHARE_MAX = 0.20       # render at most 20% of crawled pages (blueprint 9.1)


def published() -> dict[str, float]:
    """Thresholds the report states to the reader (each becomes a numbers row)."""
    return {"TITLE_MIN": TITLE_MIN, "TITLE_MAX": TITLE_MAX, "DESC_MIN": DESC_MIN,
            "DESC_MAX": DESC_MAX}
