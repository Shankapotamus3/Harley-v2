"""The exposure ladder.

Four claims about how observed you are right now, in order. This module knows
the rungs and nothing about any particular place - the default comes from
venue.py and the sub's own answer always beats it.

Pure functions over a four-value enum. No state, no I/O, no randomness.
"""

import logging

from .text import any_hit
from .venue import privacy as privacy_default

logger = logging.getLogger(__name__)

PRIVACY_LEVELS = [
    ("alone", "Nobody around",
     "Nobody can see them and nobody can walk in"),
    ("caught", "Could be caught",
     "Nobody can see them yet, but someone could come through a door at any moment"),
    ("about", "People about",
     "People are within sight, going about their own business, none of them looking"),
    ("watched", "Being watched",
     "People are looking at them, or are close enough to"),
]

EXPOSURE_LADDER = [k for k, _, _ in PRIVACY_LEVELS]
PRIVACY_LABELS = {k: short for k, short, _ in PRIVACY_LEVELS}
PRIVACY_DESC = {k: desc for k, _, desc in PRIVACY_LEVELS}

# Rows written before the ladder was renamed.
LEGACY_PRIVACY = {"private": "alone", "semi": "caught",
                  "exposed": "about", "public": "watched"}

# Ways a sub says "there is nothing to get behind here".
COVER_WORDS = ("no cover", "nowhere", "can't hide", "cant hide", "no hiding",
               "open plan", "open space", "out in the open", "in the open",
               "wide open", "nothing to hide behind", "nowhere to hide",
               "middle of the room", "everyone can see", "all glass", "open room")

_TOP = len(PRIVACY_LEVELS) - 1


def normalise_privacy(value):
    value = (value or "").strip().lower().strip(" .,;:!?\"'")
    value = LEGACY_PRIVACY.get(value, value)
    return value if value in PRIVACY_DESC else ""


def exposure_rank(level):
    """Index into the ladder. Accepts a rank already, for callers that have one."""
    if isinstance(level, int):
        return max(0, min(_TOP, level))
    try:
        return EXPOSURE_LADDER.index(level)
    except ValueError:
        logger.warning(f"unknown privacy level {level!r}, assuming caught")
        return 1


def effective_privacy(floor_level, target_rank):
    """A setting sets a floor. It never lowers cover. target_rank is an int."""
    floor = exposure_rank(floor_level)
    target = max(0, min(_TOP, int(target_rank or 0)))
    return EXPOSURE_LADDER[max(floor, target)]


def at_least(level, floor):
    return exposure_rank(level) >= exposure_rank(floor)


def is_public(level):
    """True from 'about' up - the band where a bystander is in the room."""
    return at_least(level, "about")


def is_no_cover(value):
    return any_hit(COVER_WORDS, value)


def _clamp(table, prof):
    """The profile can only raise the table, never lower it."""
    from_prof = normalise_privacy((prof or {}).get("privacy"))
    if not from_prof:
        return table
    return EXPOSURE_LADDER[max(exposure_rank(table), exposure_rank(from_prof))]


def baseline(state, venue_key, prof=None):
    """The sub's answer, else the profile clamped to the venue table, else the table.

    The model cannot talk a supermarket down to 'alone'. The sub can, because they
    are standing in it.
    """
    own = normalise_privacy(state.get("privacy"))
    if own:
        return own
    return _clamp(privacy_default(venue_key) or "caught", prof)


def default_for(state, venue_key, prof=None):
    """The rung before the sub has said anything. `state` is unused - kept so call
    sites don't change - but it deliberately ignores state['privacy']."""
    return _clamp(privacy_default(venue_key) or "caught", prof)
