# core/venice.py
"""Venice API client. Blocking calls run in threads; the event loop never stalls."""

import os, re, json, time, base64, logging, asyncio, threading

import requests

logger = logging.getLogger(__name__)

API = os.environ.get("VENICE_API_URL", "https://api.venice.ai/api/v1")
KEY = os.environ.get("VENICE_API_KEY", "")
MODEL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._\-]*$")
_sem = threading.Semaphore(int(os.environ.get("IMAGE_CONCURRENCY", "4")))
_local = threading.local()

IMAGE_FORMAT = os.environ.get("IMAGE_FORMAT", "png")
IMAGE_ASPECT = os.environ.get("IMAGE_ASPECT", "3:4")
IMAGE_RESOLUTION = os.environ.get("IMAGE_RESOLUTION", "2K")
IMAGE_WIDTH = int(os.environ.get("IMAGE_WIDTH", "960"))
IMAGE_HEIGHT = int(os.environ.get("IMAGE_HEIGHT", "1280"))
IMAGE_STEPS = os.environ.get("IMAGE_STEPS", "45")
IMAGE_CFG = os.environ.get("IMAGE_CFG", "7.5")
MINIMAL_PAYLOAD = os.environ.get("IMAGE_MINIMAL", "1") == "1"
IMAGE_DEADLINE = float(os.environ.get("IMAGE_DEADLINE", "240"))
SPEC_TTL = 600

TEXT_MODEL = os.environ.get("TEXT_MODEL", "venice-uncensored-role-play")
TASK_TEXT_MODEL = os.environ.get("TASK_TEXT_MODEL") or TEXT_MODEL
CHAT_TEXT_MODEL = os.environ.get("CHAT_TEXT_MODEL") or TEXT_MODEL

VISION_MODEL = os.environ.get("VISION_MODEL", "qwen-3-8-flash")
_VISION_TAIL = ("google-gemma-4-26b-a4b-it", "mistral-small-3-2-24b-instruct")
# Blank counts as unset here. A var that exists with "" returns "" from environ.get, so the
# fallback string would never apply and the chain would collapse to the primary alone.
VISION_EXTRA = [m.strip() for m in os.environ.get("VISION_CHAIN", "").split(",") if m.strip()]


def _vision_chain():
    """Primary, then the tail, then anything else in env. The tail is unconditional so no env
    value can leave the chain shorter than three."""
    seen, out = set(), []
    for m in [VISION_MODEL] + list(_VISION_TAIL) + VISION_EXTRA:
        if m and m not in seen:
            seen.add(m)
            out.append(m)
    return out


VISION_CHAIN = _vision_chain()
if not VISION_CHAIN:
    VISION_CHAIN = list(_VISION_TAIL)
# Boot line. If this is missing from the logs, the build did not take.
logger.info(f"vision chain: {VISION_CHAIN}")

PROBE_MODELS = [m.strip() for m in os.environ.get(
    "PROBE_MODELS", "openai-gpt-oss-120b,gemma-4-31b-it").split(",") if m.strip()]

# Canonical order for the keyboard. MODEL_EXPLICIT stays the membership test.
EXPLICIT_MODELS = ("chroma", "lustify-v8", "wai-illu")
MODEL_EXPLICIT = set(EXPLICIT_MODELS)

KNOWN_MODELS = {
    "grok-imagine-image": {"mode": "ratio",
                           "ratios": ["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"],
                           "res": ["1K", "2K"]},
    "nano-banana-pro": {"mode": "ratio",
                        "ratios": ["1:1", "4:3", "3:4", "16:9", "9:16", "3:2", "2:3"],
                        "res": ["1K", "2K"]},
    "chroma": {"mode": "pixels", "max_w": 1280, "max_h": 1280, "steps_max": 10},
    "lustify-v8": {"mode": "pixels", "max_w": 1280, "max_h": 1280, "steps_max": 50},
    "z-image-turbo": {"mode": "pixels", "max_w": 1280, "max_h": 1280, "steps_max": 8},
}

IMAGE_MODEL = os.environ.get("IMAGE_MODEL", "chroma")
IMAGE_MODEL_REWARD = os.environ.get("IMAGE_MODEL_REWARD", "chroma")
IMAGE_FALLBACKS = [m.strip() for m in os.environ.get("IMAGE_FALLBACKS", "lustify-v8").split(",")
                   if m.strip()]

_SPECS = {}
_SPEC_LOCK = threading.Lock()
_PROTECTED = {"prompt", "model", "format", "safe_mode"}

for _m in [IMAGE_MODEL, IMAGE_MODEL_REWARD] + IMAGE_FALLBACKS:
    if not MODEL_ID_RE.match(_m):
        raise SystemExit(f"bad model id in env: {_m!r}")
del _m

if not KEY:
    logger.warning("VENICE_API_KEY is empty - every call will 401")


def _session():
    s = getattr(_local, "s", None)
    if s is None:
        s = requests.Session()
        _local.s = s
    return s


def headers():
    return {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}


def _check(r, path):
    if r.status_code != 200:
        raise RuntimeError(f"{path} HTTP {r.status_code}: {r.text[:160]}")


async def post(path, payload, timeout=60):
    r = await asyncio.to_thread(_session().post, f"{API}{path}", headers=headers(),
                                json=payload, timeout=timeout)
    _check(r, path)
    return r.json()


async def get(path, timeout=30):
    r = await asyncio.to_thread(_session().get, f"{API}{path}", headers=headers(),
                                timeout=timeout)
    _check(r, path)
    return r.json()


def _fetch_spec(model):
    """Constraints for a model. Only successful fetches are cached."""
    with _SPEC_LOCK:
        hit = _SPECS.get(model)
        if hit and time.time() - hit[1] < SPEC_TTL:
            return hit[0]
    spec = {}
    try:
        r = _session().get(f"{API}/models?type=image", headers=headers(), timeout=30)
        if r.status_code == 200:
            payload = r.json()
            for m in (payload.get("data") or payload):
                if m.get("id") == model:
                    spec = m.get("model_spec") or {}
                    break
        else:
            logger.warning(f"spec fetch {model}: HTTP {r.status_code}")
            return spec
    except Exception as e:
        logger.warning(f"spec fetch {model}: {e}")
        return spec
    with _SPEC_LOCK:
        _SPECS[model] = (spec, time.time())
    return spec


def get_spec(model, nude=False):
    m = model or (IMAGE_MODEL_REWARD if nude else IMAGE_MODEL)
    raw = _fetch_spec(m)
    c = raw.get("constraints") or {}
    known = KNOWN_MODELS.get(m, {})
    spec = {"model": m, "output_format": IMAGE_FORMAT, "mode": "pixels",
            "width": 0, "height": 0, "aspect_ratio": None, "resolution": None,
            "steps": None, "cfg": None}
    if c.get("aspectRatios") or (not c and known.get("mode") == "ratio"):
        ratios = c.get("aspectRatios") or known.get("ratios") or ["3:4"]
        if IMAGE_ASPECT in ratios:
            spec["aspect_ratio"] = IMAGE_ASPECT
        else:
            spec["aspect_ratio"] = ratios[0]
            logger.info(f"{m} has no {IMAGE_ASPECT}, using {ratios[0]}")
        spec["mode"] = "ratio"
        res = c.get("resolutions") or known.get("res") or ["1K", "2K"]
        spec["resolution"] = IMAGE_RESOLUTION if IMAGE_RESOLUTION in res else res[-1]
    else:
        div = max(1, int(c.get("widthHeightDivisor") or 8))
        max_w = int(c.get("maxWidth") or known.get("max_w") or 1280)
        max_h = int(c.get("maxHeight") or known.get("max_h") or 1280)
        spec["width"] = max(div, (min(IMAGE_WIDTH, max_w) // div) * div)
        spec["height"] = max(div, (min(IMAGE_HEIGHT, max_h) // div) * div)
        res = c.get("resolutions")
        if res or c.get("defaultResolution"):
            res = res or ["1K", "2K"]
            spec["resolution"] = IMAGE_RESOLUTION if IMAGE_RESOLUTION in res else res[-1]
        max_steps = int((c.get("steps") or {}).get("max") or known.get("steps_max") or 30)
        if not MINIMAL_PAYLOAD:
            spec["steps"] = min(int(IMAGE_STEPS), max_steps)
            spec["cfg"] = float(IMAGE_CFG)
    return spec


def load_specs():
    for m in {IMAGE_MODEL, IMAGE_MODEL_REWARD}:
        spec = _fetch_spec(m)
        if spec:
            logger.info(f"BOOT SPEC {m}: {json.dumps(spec)}")
        else:
            logger.warning(f"BOOT SPEC {m}: EMPTY, falling back to KNOWN_MODELS")


def payload(prompt, spec, negative=None):
    data = {"model": spec["model"], "prompt": prompt, "format": spec["output_format"],
            "safe_mode": False}
    if negative:
        data["negative_prompt"] = negative
    if spec["mode"] == "ratio":
        data["aspect_ratio"] = spec["aspect_ratio"]
        if spec["resolution"]:
            data["resolution"] = spec["resolution"]
    else:
        data["width"] = spec["width"]
        data["height"] = spec["height"]
        if spec["resolution"]:
            data["resolution"] = spec["resolution"]
        if spec["steps"]:
            data["steps"] = spec["steps"]
            data["cfg_scale"] = spec["cfg"]
    return data


def prune(data, body):
    try:
        err = json.loads(body)
    except Exception:
        return False
    issues = err.get("issues") or err.get("errors") or []
    if not isinstance(issues, list):
        return False
    changed = False
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        path = issue.get("path") or []
        keys = [str(k) for k in (issue.get("keys") or [])]
        if isinstance(path, list) and path:
            keys.append(str(path[-1]))
        if issue.get("code") in ("too_big", "too_small") and isinstance(path, list) and path:
            k = str(path[-1])
            bound = issue.get("maximum") if issue.get("code") == "too_big" else issue.get("minimum")
            if k in data and bound is not None:
                try:
                    data[k] = type(data[k])(bound)
                    changed = True
                    continue
                except Exception:
                    pass
        for k in keys:
            k = k.split(".")[-1]
            if k in data and k not in _PROTECTED:
                data.pop(k, None)
                changed = True
    return changed


def extract(result):
    if not result.get("images"):
        return None
    d = result["images"][0]
    if isinstance(d, bytes):
        return d
    if not isinstance(d, str):
        return None
    if d.startswith("http"):
        r = _session().get(d, timeout=60)
        ct = r.headers.get("content-type", "")
        return r.content if r.status_code == 200 and ct.startswith("image/") else None
    if d.startswith("data:image"):
        return base64.b64decode(d.split(",", 1)[1])
    try:
        return base64.b64decode(d, validate=True)
    except Exception:
        return None


def post_image(data, model):
    for attempt in range(3):
        try:
            with _sem:
                r = _session().post(f"{API}/image/generate", headers=headers(), json=data,
                                    timeout=180)
        except Exception as e:
            logger.error(f"image transport [{model}] attempt {attempt}: {e}")
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
            return None
        logger.info(f"image status [{model}]: {r.status_code}")
        if r.status_code == 200:
            return extract(r.json())
        if r.status_code == 429 and attempt < 2:
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 400 and attempt < 2 and prune(data, r.text):
            logger.warning(f"[{model}] pruned to {sorted(data.keys())}")
            continue
        logger.error(f"image error [{model}]: {r.status_code} - {r.text[:300]}")
        return None
    return None


async def request_image(prompt, negative, spec):
    deadline = time.monotonic() + IMAGE_DEADLINE
    chain = [spec["model"]] + [m for m in IMAGE_FALLBACKS if m != spec["model"]]
    for i, model in enumerate(chain):
        if time.monotonic() > deadline:
            logger.warning(f"image deadline hit after {i} models")
            return None
        current = spec if i == 0 else await asyncio.to_thread(get_spec, model)
        raw = await asyncio.to_thread(post_image, payload(prompt, current, negative), model)
        if raw:
            return raw
    return None


async def chat(messages, system, temperature=0.9, max_tokens=500, model=None,
               frequency_penalty=0.0):
    for attempt in range(2):
        try:
            data = await post("/chat/completions", {
                "model": model or CHAT_TEXT_MODEL,
                "messages": [{"role": "system", "content": system}] + list(messages),
                "temperature": temperature, "max_tokens": max_tokens,
                **({"frequency_penalty": frequency_penalty} if frequency_penalty else {}),
                "venice_parameters": {"strip_thinking_response": True},
            }, timeout=60)
            return data["choices"][0]["message"]["content"]
        except Exception as e:
            logger.error(f"chat attempt {attempt}: {e}")
            if "HTTP 401" in str(e):
                return None
            if attempt == 0:
                await asyncio.sleep(1.5)
    return None


# safe_mode is an /image/generate key. /chat/completions rejects it outright, so the vision
# ladder never sends it.
_TERSE = ("\n\nDoes this photo show it? Reply exactly:\n"
          "VERIFIED: yes/no\nMISSING: <what is absent, or none>\nREASON: <one short line>")


def _shorten(prompt, limit=600):
    """Trim a rejected prompt to its leading sentences."""
    text = re.sub(r"\s+", " ", prompt).strip()
    if len(text) <= limit:
        return None
    cut = text[:limit]
    tail = cut[int(limit * 0.5):]
    if "." in tail:
        cut = cut[:cut.rindex(".") + 1]
    return cut


def _skeleton(prompt, limit=220):
    """Bare ask: the task, then the reply format. Nothing else to object to."""
    text = re.sub(r"\s+", " ", prompt).strip()
    cut = text[:limit]
    tail = cut[int(limit * 0.5):]
    if "." in tail:
        cut = cut[:cut.rindex(".") + 1]
    return cut + _TERSE


def _smaller(image_b64, edge=512, quality=70):
    """(b64, mime) of a smaller copy, or (None, None). Less detail is less to inspect."""
    try:
        from . import render
        small = render._reencode(base64.b64decode(image_b64), quality=quality, max_side=edge)
        if small:
            return base64.b64encode(small).decode("ascii"), "image/jpeg"
        logger.info("downscale produced nothing")
    except Exception as e:
        logger.info(f"downscale failed: {e}")
    return None, None


def _vision_payload(model, text, image_b64, mime, temperature, max_tokens):
    return {
        "model": model,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
        ]}],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "venice_parameters": {"strip_thinking_response": True},
    }


async def analyze_image(image_b64, mime, prompt, temperature=0.0, max_tokens=800):
    """Walk the chain, shrinking the ask at each step.

    A 422 is a policy rejection and it belongs to the request, not the model: retry with the
    prompt cut to its leading sentence, then with a stripped prompt and a smaller copy of the
    image, then move on. A 200 with nothing in it is a thinking model that spent its budget on
    reasoning, so it counts as a failure too. Anything else is a transport fault - next model.
    """
    ladder = [(prompt, image_b64, mime)]
    short = _shorten(prompt)
    if short:
        ladder.append((short, image_b64, mime))
    small_b64, small_mime = await asyncio.to_thread(_smaller, image_b64)
    # A downscale that fails is not a dead rung - strip the prompt against the original.
    ladder.append((_skeleton(prompt), small_b64 or image_b64, small_mime or mime))
    chain = VISION_CHAIN or list(_VISION_TAIL)
    logger.info(f"vision ladder {len(ladder)} rungs, chain {chain}")

    for model in chain:
        for rung, (text, b64, mime_type) in enumerate(ladder, start=1):
            try:
                data = await post("/chat/completions",
                                  _vision_payload(model, text, b64, mime_type,
                                                  temperature, max_tokens), timeout=45)
            except Exception as e:
                msg = str(e)
                logger.warning(f"vision {model} rung {rung}/{len(ladder)}: {msg[:200]}")
                if "HTTP 401" in msg:
                    return None
                if "HTTP 422" in msg:
                    continue
                break
            choice = (data.get("choices") or [{}])[0]
            out = ((choice.get("message") or {}).get("content") or "").strip()
            if out:
                if rung > 1:
                    logger.info(f"vision {model}: cleared on rung {rung}")
                return out
            logger.warning(f"vision {model} rung {rung}/{len(ladder)}: empty reply")
    logger.warning(f"vision: every rung rejected on all {len(chain)} models")
    return None


def parse_probe_lines(content):
    out, seen = [], set()
    for line in content.splitlines():
        t = re.sub(r"^[\-\*\d\.\)]+\s*", "", line.strip()).strip(" .")
        if not t or len(t) > 30 or t.lower() in seen:
            continue
        seen.add(t.lower())
        out.append(t)
    return out


async def _probe_call(prompt, limit=8, minimum=4):
    for model in PROBE_MODELS:
        for attempt in range(2):
            try:
                r = await asyncio.to_thread(
                    _session().post, f"{API}/chat/completions", headers=headers(),
                    json={"model": model, "messages": [{"role": "user", "content": prompt}],
                          "temperature": 0.8, "max_tokens": 260}, timeout=25)
            except Exception as e:
                logger.warning(f"probe {model}: {e}")
                break
            if r.status_code == 429 and attempt == 0:
                await asyncio.sleep(1.5)
                continue
            if r.status_code != 200:
                break
            items = parse_probe_lines(r.json()["choices"][0]["message"]["content"])
            if len(items) >= minimum:
                return items[:limit]
            break
    return []


async def generate_probes(location, rooms=None, known=None):
    """What the room can carry, not what it contains."""
    known = known or []
    where = f"a {location}, specifically the {', '.join(rooms)}" if rooms else f"a {location}"
    avoid = f"\nDo NOT repeat any of these: {', '.join(known[:20])}." if known else ""
    prompt = (f"List 8 things in {where} that a photo task could be built around. "
              f"Think about what a task needs, not what the room contains: something to bend over, "
              f"something to hold or tie to, something to kneel on, a mirror at a usable angle, "
              f"a door that shuts, something overhead, a hard or cold surface. "
              f"Name the object and where it is: \"towel rail by the shower\". "
              f"Real and specific, one per line, no numbering.{avoid}")
    return await _probe_call(prompt, 8, 4)


async def generate_rooms(location):
    prompt = (f"List up to 8 parts of a {location} that a photo task could be set in. "
              f"Short labels, one to three words, the way someone who actually goes there would "
              f"name them: \"the lane\", \"the shoe counter\", \"the car park\". "
              f"Use the vocabulary of that specific kind of place - do not import words from "
              f"other venues. Only parts that exist in one. One per line, no numbering.")
    return await _probe_call(prompt, 8, 3)


async def generate_venue_typical(location):
    prompt = (f"List 8 physical things a {location} definitely has. Mundane and specific: "
              f"\"the ball return\", \"the scoring console\", \"the shoe rack\". "
              f"No abstractions, no room names, no furniture categories. "
              f"One per line, no numbering.")
    return await _probe_call(prompt, 8, 3)