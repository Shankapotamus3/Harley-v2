# core/slots.py
"""Which intake question to ask next, and how stale each answer is."""

import json, logging
from datetime import datetime, timezone, timedelta

from . import privacy, tasks as tk

logger = logging.getLogger(__name__)

STALE = {"outfit": timedelta(hours=8), "location": timedelta(hours=6)}
ORDER = ["gender", "location", "outfit", "privacy"]


def _asked(state):
    raw = state.get("asked")
    if isinstance(raw, dict):
        return raw
    try:
        val = json.loads(raw or "{}")
        return val if isinstance(val, dict) else {}
    except (TypeError, ValueError):
        return {}


def _skipped(state):
    raw = state.get("slot_skipped")
    if isinstance(raw, list):
        return raw
    try:
        val = json.loads(raw or "[]")
        return val if isinstance(val, list) else []
    except (TypeError, ValueError):
        return []


def _filled(state, key):
    if key == "gender":
        return bool(state.get("gender"))
    if key == "location":
        return bool(state.get("location"))
    if key == "outfit":
        return tk.has_outfit(state)
    if key == "privacy":
        return bool(privacy.normalise_privacy(state.get("privacy")))
    if key == "hide_spot":
        return bool(state.get("hide_spot"))
    return True


def _stale(state, key, now, asked=None):
    window = STALE.get(key)
    if not window:
        return False
    stamp = (asked if asked is not None else _asked(state)).get(key)
    if not stamp:
        return False
    try:
        return now - datetime.fromisoformat(stamp) > window
    except (TypeError, ValueError):
        logger.warning(f"bad asked timestamp for {key}: {stamp!r}")
        return False


def next_gap(state, now=None):
    now = now or datetime.now(timezone.utc)
    skipped = _skipped(state)
    asked = _asked(state)
    for key in ORDER:
        stale = _stale(state, key, now, asked)
        if _filled(state, key) and not stale:
            continue
        if key in skipped and not stale:
            continue
        return key
    return None


def mark_asked(state, key):
    asked = dict(_asked(state))
    asked[key] = datetime.now(timezone.utc).isoformat()
    state["asked"] = asked


def mark_skipped(state, key):
    skipped = [k for k in _skipped(state) if k != key]
    skipped.append(key)
    state["slot_skipped"] = skipped[-20:]