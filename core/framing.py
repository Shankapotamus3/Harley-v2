# core/framing.py
"""Selfie reality checks and the element filter. No network, no state."""

import re

SELFIE_INVISIBLE = {"phone", "the phone", "your phone", "mobile", "smartphone",
                    "camera", "the camera"}
MIRROR_HINTS = ("mirror", "reflection", "reflected", "in the glass", "at the basin")

# Furniture. Never the exposure on its own.
SCENE_HINTS = ("mirror", "stall", "door", "window", "floor", "wall", "ceiling", "counter",
               "shelf", "lane", "table", "chair", "bench", "basin", "sink", "corridor",
               "aisle", "room", "background", "frame", "lamp", "light", "phone", "camera",
               "edge", "glass", "curtain", "blind")

# Body and clothing. Beats SCENE_HINTS when both match, so a robe or a hand stays an element.
BODY_HINTS = ("hand", "hands", "arm", "arms", "wrist", "finger", "thumb", "shoulder", "chest",
              "breast", "nipple", "stomach", "belly", "waist", "hip", "thigh", "knee", "leg",
              "foot", "feet", "back", "neck", "throat", "jaw", "face", "mouth", "lip", "arse",
              "ass", "butt", "cock", "balls", "cunt", "pussy", "robe", "towel", "top", "shirt",
              "bra", "knicker", "pant", "jean", "skirt", "dress", "short", "sock", "shoe",
              "waistband", "zip", "button", "hem", "strap", "collar", "sleeve")

STOPWORDS = {"the", "and", "with", "your", "you", "for", "from", "into", "onto", "that",
             "this", "then", "them", "they", "there", "have", "has", "are", "was", "were",
             "will", "can", "just", "not", "but", "one", "two", "all", "any", "own", "out",
             "off", "down", "over", "under", "while", "until", "still", "only", "very"}

MAX_KEEP = 6
_WORD = re.compile(r"[a-z0-9]+")


def needs_mirror(task_text):
    t = (task_text or "").lower()
    return any(h in t for h in MIRROR_HINTS)


def is_scene(item):
    i = (item or "").lower()
    if any(w in i for w in BODY_HINTS):
        return False
    return any(w in i for w in SCENE_HINTS)


def unachievable(item, task_text):
    i = (item or "").lower().strip(" .")
    return any(w in i for w in SELFIE_INVISIBLE) and not needs_mirror(task_text)


def split_missing(missing):
    """Split on commas, semicolons and standalone 'and'. Parentheses are respected."""
    parts, buf, depth = [], [], 0
    for tok in re.split(r"([,;()])", missing or ""):
        if tok == "(":
            depth += 1
            buf.append(tok)
        elif tok == ")":
            depth = max(0, depth - 1)
            buf.append(tok)
        elif tok in (",", ";"):
            if depth:
                buf.append(tok)
            else:
                parts.append("".join(buf))
                buf = []
        else:
            buf.append(tok)
    parts.append("".join(buf))
    out = []
    for chunk in parts:
        for piece in re.split(r"\s+and\s+", chunk.strip()):
            piece = piece.strip(" .;:-\u2013")
            if piece:
                out.append(piece)
    return out


def _tokens(text):
    out = set()
    for w in _WORD.findall((text or "").lower()):
        if len(w) > 2 and w not in STOPWORDS:
            out.add(w[:-1] if w.endswith("s") and len(w) > 3 else w)
    return out


def _shares(item, wanted):
    return bool(_tokens(item) & wanted)


def relevant(missing, task_text, target=None):
    """Only the items the sub was actually asked for.

    With a follow-up target, an item must match the target. Otherwise it must be grounded in the
    task text. If nothing survives, the original list is returned so a real mismatch still fails.
    """
    parts = split_missing(missing)
    wanted = _tokens(target) if target else _tokens(task_text)
    if wanted:
        kept = [p for p in parts if _shares(p, wanted)]
        if kept:
            return kept[:MAX_KEEP]
    return parts[:MAX_KEEP]


def usable_missing(missing, task_text):
    """Kept for older callers: selfie-invisible items removed."""
    return [p for p in split_missing(missing) if not unachievable(p, task_text)]