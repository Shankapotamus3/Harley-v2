# core/contract.py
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
             "kerb", "wall", "block", "table", "counter", "bed", "deck", "rail")

NOT_STANDABLE = ("floor", "ground", "spot", "toes", "tiptoe", "tiptoes", "mat")

ASK_PATTERNS = (
    r"\bask (someone|somebody|a (stranger|passer[- ]by|member of staff|staff member))\b",
    r"\bask them to\b",
    r"\bhand (your |the )?phone (to|over)\b",
    r"\b(has|have|get|gets) (someone|somebody|a stranger) (to )?(hold|take)\b",
    r"\bsomeone (holds|takes|shoots|frames) (it|the photo)\b",
)

STAND_PATTERN = r"\b(?:stand\w*|climb\w*|perch\w*|up) on (?:the |a )?(\w+)"


def derive(level, prof):
    """The per-task contract. Deterministic from the profile - no randomness."""
    rank = privacy.exposure_rank(level)
    prof = prof or {}
    shelter = str(prof.get("shelter") or "none").strip().lower().strip(".")
    if shelter not in SHELTER_TEXT:
        shelter = "none"

    people = str(prof.get("bystanders") or "").strip()
    if rank == 0:
        people = people or "nobody - and nobody can walk in"
    elif rank == 1:
        people = people or "nobody yet - but someone could come through"
    elif not people:
        people = "people about, not looking" if rank == 2 else "people about, and looking"

    stand_on = [f for f in (prof.get("fittings") or [])
                if any(w in f.lower() for w in STANDABLE)
                and not any(w in f.lower() for w in NOT_STANDABLE)]

    return {
        "rank": rank,
        "people": people,
        "staff": bool(prof.get("staff")),
        "shelter": shelter,
        "stand_on": stand_on[:2],
        "may_wait": rank >= 2,
        "may_step_out": rank >= 2,
        # At watched with no shelter, standing puts them above the crowd and on show.
        "may_stand": bool(stand_on) and not (rank >= 3 and shelter == "none"),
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
    if c["may_stand"]:
        lines.append(f"- They may stand on: {', '.join(c['stand_on'])}")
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
        if m.group(1) not in NOT_STANDABLE:
            return "stood on something"
    return None