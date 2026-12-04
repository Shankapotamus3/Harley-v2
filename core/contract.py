"""What the task is allowed to assume about other people.

Nobody in a public place agreed to anything, so the only safe rule is that the task works
without a word being said to anyone. This module turns the venue profile into a short,
deterministic statement of that, so the prompt can be told it and checks can run against it.

Cover is not guarded. The profile supplies the spots and the prompt offers them; whether a
draft happens to name one is style, not fact, so it does not cost a retry.
"""

import re

from . import privacy

SHELTER_TEXT = {
    "none": "nothing - open ground, the sightline is theirs",
    "thin": "one thing to get behind, and only if they move",
    "good": "something solid to put their back to",
}

STANDABLE = ("bench", "seat", "chair", "stool", "ledge", "step", "plinth", "lounger",
             "kerb", "wall", "block", "table", "counter", "bed", "deck", "rail", "stage",
             "platform", "dais", "sill", "couch", "sofa", "return")

NOT_STANDABLE = ("floor", "ground", "spot", "toes", "tiptoe", "tiptoes", "mat",
                 "leg", "legs", "foot", "feet", "knee", "knees", "hand", "hands",
                 "one", "both", "tippy")

ASK_PATTERNS = (
    # "ask a barman", "ask the person next to you", "ask whoever is behind the bar"
    r"\bask (someone|somebody|anyone|whoever)\b",
    r"\bask (a|the) (stranger|passer[- ]by|member of staff|staff member|bartender|barman|"
    r"barista|server|waiter|waitress|host|hostess|receptionist|concierge|attendant|"
    r"cashier|guest|customer|guy|man|woman|lady|person|member)\b",
    r"\bask (the |a )?(staff|bar staff|desk|front desk|reception)\b",
    r"\bask (the |a )?(person|guy|man|woman|lady|someone|somebody) "
    r"(next to|beside|near|opposite|behind|in front of) you\b",
    r"\bask them to\b",
    r"\bask for (a hand|help)\b",
    r"\bflag (someone|somebody|a stranger|a passer[- ]by) down\b",
    r"\bcatch (someone|somebody|a stranger)(?:'s|s') (eye|attention)\b",
    r"\bhand (your |the )?phone (to|over)\b",
    r"\bphone (handed|passed) (to|over)\b",
    r"\b(has|have|get|gets|getting) (someone|somebody|a stranger|a passer[- ]by|them) "
    r"(to )?(hold|take|snap|shoot|frame|photograph|press)\b",
    r"\bsomeone (holds|takes|snaps|shoots|frames|photographs) (it|the photo)\b",
)

STAND_PATTERN = r"\b(?:stand\w*|climb\w*|perch\w*|step\w*|up) on(?:to)? (?:the |a |your |one )?([a-z]+(?: [a-z]+)?)"


def derive(level, prof, venue_key=None):
    """The per-task contract. Deterministic from the profile - no randomness."""
    rank = privacy.exposure_rank(level)
    prof = prof or {}
    shelter = str(prof.get("shelter") or "none").strip().lower().strip(".")
    if shelter not in SHELTER_TEXT:
        shelter = "none"

    people = prof.get("bystanders") or ""
    if isinstance(people, (list, tuple)):
        people = ", ".join(str(p) for p in people)
    people = str(people).strip()

    if rank == 0:
        people = people or "nobody - and nobody can walk in"
    elif rank == 1:
        people = people or "nobody yet - but someone could come through"
    elif not people:
        people = "people about, not looking" if rank == 2 else "people about, and looking"

    # The profile's own fittings, plus the venue table's, so a thin model reply
    # cannot switch standing off by itself.
    fittings = [str(f) for f in (prof.get("fittings") or [])]
    if venue_key:
        from . import venue as _venue
        for f in _venue.standable(venue_key):
            if f not in fittings:
                fittings.append(f)
    stand_on = [f for f in fittings
                if any(w in f.lower() for w in STANDABLE)
                and not any(w in f.lower() for w in NOT_STANDABLE)]

    degraded = bool(prof.get("degraded"))

    return {
        "rank": rank,
        "people": people,
        "staff": bool(prof.get("staff")),
        "shelter": shelter,
        "stand_on": stand_on[:2],
        "fittings_known": not degraded,
        "degraded": degraded,
        "may_wait": rank >= 2,
        "may_step_out": rank >= 2,
        # At watched with no shelter, standing puts them above the crowd and on show.
        "may_stand": degraded or (bool(stand_on) and not (rank >= 3 and shelter == "none")),
        "must_name_cover": rank >= 2,
        "must_stay_put": rank <= 1,
    }


def block(c):
    """Prompt text. Short, and stated as fact rather than advice."""
    lines = [
        f"- Who is about: {c['people']}",
        f"- Staff: {'someone working here, not watching you' if c['staff'] else 'none'}",
        f"- Between you and them: {SHELTER_TEXT[c['shelter']]}",
        "- Asked to help: nothing asked of anyone - no holding, no taking the photo, no counting",
    ]
    if c["may_wait"]:
        lines.append("- Waiting is allowed, described as an event - until a group turns away")
    if c["may_step_out"]:
        lines.append("- One step out of the flow is allowed. Not fully outside.")
    else:
        lines.append("- Nothing leaves the room")
    if c["may_stand"] and c["stand_on"]:
        lines.append(f"- They may stand on: {', '.join(c['stand_on'])}")
    elif c["may_stand"]:
        pass  # unknown fittings - do not forbid standing, do not promise anything
    else:
        lines.append("- Nothing to stand on. Keep them on their feet")
    if c["must_name_cover"]:
        lines.append("- Put something between them and the sightline")
    else:
        lines.append("- No cover needed")
    return "\n".join(lines)


def guard_interaction(low):
    for pattern in ASK_PATTERNS:
        if re.search(pattern, low):
            return "asked a bystander"
    return None


def guard_standing(low, c):
    if c["may_stand"]:
        return None
    for m in re.finditer(STAND_PATTERN, low):
        words = m.group(1).split()
        if not any(w in NOT_STANDABLE for w in words):
            return "stood on something"
    return None
