# core/verify.py
"""Judge a submitted photo against the task that asked for it."""

import re, base64, logging, asyncio

from . import venice, render

logger = logging.getLogger(__name__)

MAX_MISSING = 6
MAX_REASON = 200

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
Being in the right place is not evidence - the exposure is the evidence. A tight crop is fine as
long as the element itself is clear."""

REPLY = """
Reply exactly:
ELEMENTS: <the list you made>
VERIFIED: yes/no
MISSING: <every absent element, comma separated, or "none">
REASON: <what you can actually see, five words>"""

_BULLET = re.compile(r"^[\s>*_#\-\u2022]+")
_LABEL = r"\s*[:\-\u2013]?\s*"
_NOTHING = ("none", "n/a", "na", "-", "nothing", "nil", "no", "none.")

# Markdown, bullets and header noise all show up in real replies. Strip it before matching.
def _clean(line):
    line = _BULLET.sub("", line or "")
    line = line.replace("**", "").replace("__", "").replace("`", "")
    return line.strip().strip("*_ ").strip()


def parse(response):
    verified, missing, reason = "no", None, "No reason given"
    if not response or not response.strip():
        return verified, missing, "Verifier returned nothing"

    saw_verdict = False
    for raw_line in response.splitlines():
        line = _clean(raw_line)
        if not line:
            continue
        m = re.match(rf"VERIFIED{_LABEL}(yes|no)\b", line, re.IGNORECASE)
        if m:
            verified, saw_verdict = m.group(1).lower(), True
            continue
        m = re.match(rf"MISSING{_LABEL}(.*)$", line, re.IGNORECASE)
        if m:
            val = _clean(m.group(1)).rstrip(".")
            if val.lower() not in _NOTHING:
                parts = [p.strip(" .;:-\u2013") for p in re.split(r"[,;]", val)]
                missing = ", ".join(p for p in parts if p)[:200] or None
                if missing:
                    missing = ", ".join(missing.split(", ")[:MAX_MISSING])
            continue
        m = re.match(rf"REASON{_LABEL}(.*)$", line, re.IGNORECASE)
        if m:
            said = _clean(m.group(1))
            if said:
                reason = said[:MAX_REASON]

    # Some models drop the labels entirely and just lead with the verdict.
    if not saw_verdict:
        head = _clean(response).lower()
        if re.match(r"^(yes|pass|verified)\b", head):
            verified = "yes"
        elif re.match(r"^(no|fail)\b", head):
            verified = "no"

    # A yes with a list attached is a no - it saw something absent.
    if verified == "yes" and missing:
        verified = "no"
    if verified == "yes":
        missing = None
    return verified, missing, reason


def _mime(data):
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _prompt(task_text, followup_target, public, worn):
    if followup_target:
        body = FOLLOWUP.format(target=followup_target, task=task_text)
    else:
        body = WHOLE.format(task=task_text, FRAMING=FRAMING)
    if public:
        body += "\n\n" + SETTING
    if worn:
        body += f"\n\nThey are wearing: {worn}."
    return body + REPLY


async def verify_photo(image_bytes, task_text, followup_target=None, public=False, worn=None):
    """(verified, missing, reason) or None if the chain is unreachable."""
    if not image_bytes or not (task_text or "").strip():
        return None
    try:
        thumb = await asyncio.to_thread(render.vision_thumb, image_bytes)
    except Exception as exc:
        # A thumbnail we cannot make is not a dead verifier - send what we were given.
        logger.warning(f"thumb failed, sending original: {exc}")
        thumb = image_bytes
    if not thumb:
        thumb = image_bytes
    b64 = base64.b64encode(thumb).decode("ascii")
    prompt = _prompt(task_text, followup_target, public, worn)

    try:
        raw = await venice.analyze_image(b64, _mime(thumb), prompt, temperature=0.0,
                                         max_tokens=400)
    except Exception as exc:
        logger.warning(f"verifier call failed: {exc}")
        return None
    if raw and raw.strip():
        return parse(raw)
    logger.warning("verifier returned nothing")
    return None