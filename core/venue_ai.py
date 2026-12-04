"""Ask the model what a place is like, clamped into a fixed shape."""

import json, logging

from . import privacy, venice

logger = logging.getLogger(__name__)

MAX_TOKENS = 900

PROMPT = """Assess this place for covert exhibitionism. The sub is underdressed and does not want
to be noticed by strangers.

Place: LOCATION

JSON only:
{
  "privacy": "alone|caught|about|watched",
  "bystanders": "one short clause - who is about, e.g. two men at the bar, one woman on the door",
  "staff": true,
  "shelter": "none|thin|good",
  "cover": ["4-6 short spots inside it where nobody would look"],
  "moves": [["one thing that raises exposure", 1-3]],
  "fittings": ["4-6 ordinary things a place like this has"]
}

privacy = how exposed simply standing there is:
alone = nobody can see you, nobody can walk in
caught = alone for now, someone could appear
about = people around, none watching you
watched = people around and looking

bystanders = who is actually there. Empty string at alone. No names, no numbers over three.
staff = true only if someone works here and would be in the room. A shop has staff. A stairwell
does not.
shelter = what the sub could physically get behind:
none = open, nothing to break a sightline
thin = a corner, a doorway, one pillar - enough if they move fast
good = shelving, a partition, a solid row of something they can put their back to

moves: 2-4 entries, the number is the level that thing forces. Only things that cost cover.
Use the place's own furniture. Include at least one that takes them out of the room, where the
place has anywhere to go. No prose.

fittings: ordinary furniture only. Include at least two things a sub could stand or climb on
where the place has any, and at least one solid thing to put their back to. "floor", "door" and
"window" do not count as something to stand on."""

_FALLBACK = {"privacy": "caught", "bystanders": "", "staff": False, "shelter": "thin",
             "cover": ["a corner", "just outside the door"],
             "moves": [["footsteps nearby", 1], ["out into the corridor", 2]],
             "fittings": ["bench", "step", "low wall", "door", "corner", "window"],
             "degraded": True}


def fallback(location):
    """Deep copy - the lists must not be shared between callers."""
    prof = json.loads(json.dumps(_FALLBACK))
    prof["location"] = location
    return prof


def _as_list(value):
    if isinstance(value, str):
        return [value]
    return value if isinstance(value, list) else []


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1")
    return bool(value)


def _short(items, cap=6):
    return [str(i).strip()[:40] for i in items if str(i).strip()][:cap]


def _clamp(raw, location):
    if not isinstance(raw, dict):
        return fallback(location)
    prof = {"location": location, "degraded": False}
    prof["privacy"] = privacy.normalise_privacy(raw.get("privacy")) or _FALLBACK["privacy"]
    prof["bystanders"] = str(raw.get("bystanders") or "").strip()[:80]
    prof["staff"] = _as_bool(raw.get("staff"))
    shelter = str(raw.get("shelter") or "").strip().lower().strip(".")
    prof["shelter"] = shelter if shelter in ("none", "thin", "good") else _FALLBACK["shelter"]
    prof["cover"] = _short(_as_list(raw.get("cover"))) or list(_FALLBACK["cover"])
    prof["fittings"] = _short(_as_list(raw.get("fittings"))) or list(_FALLBACK["fittings"])
    moves = []
    for item in _as_list(raw.get("moves"))[:4]:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        try:
            target = int(item[1])
        except (TypeError, ValueError):
            continue
        moves.append([str(item[0]).strip()[:80], max(1, min(3, target))])
    prof["moves"] = moves or [list(m) for m in _FALLBACK["moves"]]
    return prof


async def profile(state, location):
    """Cached by location in state. A degraded profile is retried, not kept."""
    cached = state.get("venue_profile") or {}
    if cached.get("location") == location and not cached.get("degraded"):
        return cached
    prof = fallback(location)
    ok = False
    try:
        raw = await venice.chat(
            [{"role": "user", "content": PROMPT.replace("LOCATION", location)}],
            "You classify places. JSON only.", temperature=0.2, max_tokens=MAX_TOKENS)
        text = (raw or "").strip()
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            prof = _clamp(json.loads(text[start:end + 1]), location)
            ok = True
    except Exception:
        logger.exception(f"venue profile failed for {location}")
    if ok:
        state["venue_profile"] = prof
    return prof
