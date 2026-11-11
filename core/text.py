# core/text.py
"""One place for word-boundary matching.

Substring matching has bitten every module in this package - "ass" in pass, "bar" in
barbecue, "post" in posture, "pet" in carpet. Everything matches on boundaries instead.
"""
import re

_CACHE = {}


def _pattern(words):
    words = tuple(w for w in words if w)
    if words not in _CACHE:
        alt = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
        _CACHE[words] = re.compile(rf"\b(?:{alt})\b", re.IGNORECASE)
    return _CACHE[words]


def hits(words, text):
    """Every word present in text, longest match first, deduped, lowercased."""
    return list(dict.fromkeys(m.group(0).lower() for m in _pattern(words).finditer(text or "")))


def any_hit(words, text):
    return _pattern(words).search(text or "") is not None