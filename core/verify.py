# core/verify.py
"""Judge a submitted photo against the task that asked for it."""

import re, base64, logging, asyncio

from . import venice, render

logger = logging.getLogger(__name__)

MAX_MISSING = 6

FRAMING = """FRAMING: the sub shoots one-handed on the phone's front camera with no mirror unless the
task names one. The phone is the camera, so it is not in its own shot. One-handed holds, partial
crops and an out-of-frame second hand are normal."""

SETTING = """This was taken somewhere public, so the setting does not matter. Judge only the exposure.
Ignore the background completely. A corridor, a wall or a crowd never fails a photo on its own."""

FOLLOWUP = """The sub was asked for ONE specific thing after an earlier photo: {target}
The original task was: {task}

The phone is the camera and is not in the shot unless the task names a mirror. If the list is
only the phone and there is no mirror, it is satisfied.

Judge ONLY whether every item in that list is clearly visible. Ignore everything else about the task.

- All of them or it fails. One present and one absent is a fail.
- Cropped out, hidden by a hand, too dark, or partly visible but unclear all count as absent."""

WHOLE = """Task: {task}

Decide whether this photo proves the task was done.

{FRAMING}

Work in three steps, in order:

1. ELEMENTS: list every element the task requires to be visible - the named body part, the state
   of the clothing, and anything the final sentence says the photo must show. Comma separated.
   Do not list the phone. It is the camera.
2. Check each one against the photo. Partly visible but unclear counts as absent.
3. All of them or it fails. Two of three elements is a no.

Fail if any element is absent, cropped out, hidden by a hand, in shadow, or still covered.
Being in the right place is not evidence - the exposure is the evidence. Do not fail for the
required element being out of frame.""" 

REPLY = """
Reply exactly:
ELEMENTS: <the list you made>
VERIFIED: yes/no
MISSING: <every absent element, comma separated, or "none">
REASON: <what you can actually see, five words>"""


def parse(response):
    verified, missing, reason = "no", None, "No reason given"
    if not response or not response.strip():
        return verified, missing, "Verifier returned nothing"
    for line in response.splitlines():
        line = line.strip().lstrip("*-_# ").rstrip("*_ ").strip()
        m = re.match(r"VERIFIED:\s*(yes|no)", line, re.IGNORECASE)
        if m:
            verified = m.group(1).lower()
            continue
        m = re.match(r"MISSING:\s*(.+)", line, re.IGNORECASE)
        if m:
            val = m.group(1).strip().rstrip(".")
            if val.lower() not in ("none", "n/a", "-", "nothing"):
                parts = [p.strip(" .") for p in val.split(",") if p.strip(" .")]
                missing = ", ".join(parts[:MAX_MISSING]) or None
            continue
        m = re.match(r"REASON:\s*(.+)", line, re.IGNORECASE)
        if m:
            reason = m.group(1).strip()[:200]
    if verified == "yes" and missing:
        verified = "no"
    return verified, missing, reason


def _prompt(task_text, followup_target, public, worn):
    if followup_target:
        body = FOLLOWUP.format(target=followup_target, task=task_text) + REPLY
    else:
        body = WHOLE.format(task=task_text, FRAMING=FRAMING) + REPLY
        if public:
            body = body.replace(FRAMING, FRAMING + "\n\n" + SETTING)
    if worn:
        body += f"\n\nThey are wearing: {worn}."
    return body


async def verify_photo(image_bytes, task_text, followup_target=None, public=False, worn=None):
    """(verified, missing, reason) or None if the chain is unreachable."""
    try:
        thumb = await asyncio.to_thread(render.vision_thumb, image_bytes)
    except Exception as exc:
        logger.warning(f"thumb failed: {exc}")
        return None
    b64 = base64.b64encode(thumb).decode("ascii")
    prompt = _prompt(task_text, followup_target, public, worn)

    raw = await venice.analyze_image(b64, "image/jpeg", prompt, temperature=0.0,
                                     max_tokens=400)
    if raw and raw.strip():
        return parse(raw)
    logger.warning("verifier returned nothing")
    return None