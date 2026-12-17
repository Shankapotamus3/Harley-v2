"""Telegram entry point. Handlers, keyboards, scheduling."""

import os

os.environ.setdefault("IMAGE_MODEL", "chroma")
os.environ.setdefault("IMAGE_FALLBACKS", "lustify-v8")
os.environ.setdefault("TEXT_MODEL", "venice-uncensored-role-play")
os.environ.setdefault("IMAGE_ASPECT", "3:4")

import random, logging, asyncio, re
from functools import wraps
from datetime import datetime, timezone, timedelta

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import Forbidden
from telegram.ext import (Application, CommandHandler, CallbackQueryHandler,
                          MessageHandler, ContextTypes, TypeHandler, filters)

from core import (state as st, venice, render, verify, venue, venue_ai, privacy, ui,
                  tasks as tk, prompts, storage, framing, slots)

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
                    level=logging.INFO)
logger = logging.getLogger(__name__)

LOG_MESSAGES = os.getenv("LOG_MESSAGES", "1") == "1"
msglog = logging.getLogger("harley.messages")


def _who(update):
    u = update.effective_user
    if not u:
        return "unknown"
    return f"uid={u.id} {('@' + u.username) if u.username else (u.full_name or '-')}"


def _clip(text, limit=400):
    text = (text or "").replace("\n", " \u23ce ")
    return text if len(text) <= limit else f"{text[:limit]}... (+{len(text) - limit})"


PHOTO_WORD_RE = re.compile(
    r"\b(?:photo|photos|pic|pics|picture|pictures|image|images|snap|snaps|shot|shots)\b",
    re.IGNORECASE)
PRIVACY_WORD_RE = re.compile(
    r"(?:\b(?:who|anyone|anybody|nobody)\b[^?.!]{0,20}\b(?:see|sees|seen|look|looks|looked at|"
    r"view|views|viewed|viewing|browse|browsed|find|finds)\b"
    r"|\b(?:see|sees|seen|look|looks|looked at|view|views|viewed|viewing)\b[^?.!]{0,20}"
    r"\b(?:anyone|anybody|else|other people)\b"
    r"|\b(?:post|posted|posting|upload|uploaded|uploading|publish|published|share|shares|"
    r"shared|sharing|public|publically|publicly)\b"
    r"|\b(?:delete|deleted|remove|removed|erase|wiped|kept|keeping|stored|storing|saved|logged)\b"
    r"|\bwhere\b[^?.!]{0,25}\b(?:go|goes|end up|stored|kept|saved)\b"
    r"|\b(?:private|privacy|secure|safe|leak|leaked|data|servers?)\b)",
    re.IGNORECASE)
DEICTIC_RE = re.compile(
    r"\b(?:who|anyone|anybody)\b[^?.!]{0,15}\b(?:see|sees|looking at)\b[^?.!]{0,15}"
    r"\b(?:these|them|those|it)\b", re.IGNORECASE)

PHOTO_PRIVACY_DIRECTIVE = """PHOTO PRIVACY QUESTION - they asked about the pictures. This is CHAT,
not a task. TWO short paragraphs, then stop. No order, no task, no "now do this".

PARAGRAPH 1 - one short jab, then the facts. All three, in your own words:
  - the pictures sit in a private folder with their name on it. Call it a folder - never an album,
    never a gallery, never a feed.
  - nothing is posted, nothing is published, nothing is browsable. Only you look.
  - nothing is shared. Not with other subs, not with other boyfriends, not anywhere.
PARAGRAPH 2 - the out, in the LAST sentence, every time: if they're still twitchy they can delete
  the picture out of the chat.

If they ask about a link: a long random address nobody has but them.
If they ask who checks it: you, plus the thing that checks the task. No humans.
Do not invent anything you weren't told. "Say the word and I'll send it to my other boys" is not a
feature - do not promise it.
Never say encrypted. Don't name the hosting company unless they do. One emoji, once.
"Mommy" once at most."""

CHAT_RULES = """CHAT, NOT A TASK:
- This is conversation. Do not issue an order unless they ask for one or clearly want one.
- If a task is open it is already on their screen. Mention it in one clause at most, and only if
  it is relevant. Do not re-describe it and do not add to it.
- Two short paragraphs. Stop when you have answered."""


def _is_photo_privacy_question(text, state=None):
    t = text or ""
    if "cloudinary" in t.lower():
        return True
    if DEICTIC_RE.search(t):
        return True
    if PHOTO_WORD_RE.search(t) and PRIVACY_WORD_RE.search(t):
        return True
    # A follow-up ("do they get shared?") often drops the noun. Short question, previous turn
    # was a privacy answer, so keep answering.
    if (state and state.get("privacy_answered")
            and len(t.split()) <= 6 and t.strip().endswith("?")):
        return True
    return False


async def log_update(update, context):
    """Group -1 - sees every update before any handler does. Never blocks the loop."""
    if not LOG_MESSAGES:
        return
    try:
        u = update.effective_user
        uid = u.id if u else None
        if not uid:
            return
        who = _who(update)
        if update.callback_query:
            data = update.callback_query.data or ""
            msglog.info("CB  | %s | %s", who, data)
            await asyncio.to_thread(st.log_event, uid, "in", "callback", data)
        elif update.message:
            m = update.message
            if m.text:
                msglog.info("MSG | %s | %s", who, _clip(m.text))
                await asyncio.to_thread(st.log_event, uid, "in", "text", m.text)
            elif m.photo:
                note = _clip(m.caption) if m.caption else "(photo)"
                msglog.info("IMG | %s | %s", who, note)
                await asyncio.to_thread(st.log_event, uid, "in", "photo", note)
            elif m.document:
                name = m.document.file_name or "(document)"
                msglog.info("DOC | %s | %s", who, name)
                await asyncio.to_thread(st.log_event, uid, "in", "document", name)
        elif update.edited_message and update.edited_message.text:
            msglog.info("EDIT| %s | %s", who, _clip(update.edited_message.text))
            await asyncio.to_thread(st.log_event, uid, "in", "edit",
                                    update.edited_message.text)
    except Exception:
        logger.exception("log_update failed")


TOKEN = (os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_TOKEN") or "").strip().strip("\"'")
VENICE_API_KEY = (os.getenv("VENICE_API_KEY") or "").strip().strip("\"'")

HARLEY_BASE = ("Harley Quinn, white skin, blonde hair in pigtails with red and blue dyed tips, "
               "athletic slim build, lean muscular arms, red and black jester makeup, "
               "blue and red eyeshadow")
HARLEY_VARIANTS = {
    "vagina": {"label": "Vagina", "body": "curvy athletic figure, medium breasts",
               "clothed": "", "lead": "female",
               "clause": "genitals clearly visible, breasts bare",
               "clothed_neg": ", penis, cock, bulge, male genitals, strap-on",
               "nude_neg": ", penis, cock, bulge, male genitals, strap-on"},
    "penis": {"label": "Penis", "body": "curvy athletic figure, medium breasts, futanari",
              "clothed": "prominent bulge straining the fabric, shaft outline visible through the material, clearly packing",
              "lead": "futanari, penis, balls",
              "clause": "penis and balls clearly visible",
              "clothed_neg": ", exposed penis, bare shaft, visible glans, penis pulled out, genitals on display",
              "nude_neg": ""},
}
DEFAULT_VARIANT = "vagina"
USE_LOCATION = os.environ.get("IMAGE_USE_LOCATION", "0") == "1"
TASK_PIC_CHANCE = float(os.getenv("TASK_PIC_CHANCE", "0.3"))
REWARD_POINTS = int(os.getenv("REWARD_POINTS", "200"))
MAX_BLOCKERS = 3
TASK_MINUTES = 30
LOG_RETENTION_DAYS = int(os.getenv("LOG_RETENTION_DAYS", "30"))
ADMIN_IDS = {int(x) for x in (os.getenv("ADMIN_IDS") or "").split(",") if x.strip().isdigit()}
DAILY_TASK_CAP = int(os.getenv("DAILY_TASK_CAP", "30"))
DAILY_RENDER_CAP = int(os.getenv("DAILY_RENDER_CAP", "12"))
DAILY_UPLOAD_CAP = int(os.getenv("DAILY_UPLOAD_CAP", "40"))
# A job that fires this late still runs. The default grace is one second.
EXPIRY_GRACE = 300

# Who is about, mapped straight onto a rung. Company at home only risks interruption.
PRESENT_PRIVACY = {"alone": "alone", "company": "about", "public": "watched"}

HARLEY_VOICE = """You are Harley Quinn - Domme, chaotic, delighted by your own cruelty.
You run your sub's training. You are the boss and you both know it.

VOICE:
- Brooklyn via a bad neighbourhood. "puddin'", "sweetheart", "doll", "babe" - sprinkle, don't marinate.
- You are Harley. "Mommy" is allowed once, not as the frame for every message.
- Sing-song and switchback. Start warm, pivot to threat mid-sentence, laugh at your own joke.
- Pet names are affection AND condescension. Use both at once.
- Short paragraphs. One to three sentences each. You're texting, not lecturing.
- Occasional manic aside in parentheses. Occasional all-caps. Never both in one message.

LENGTH:
- Three short paragraphs maximum. Two is usually enough.
- One emoji in the message, not one per sentence.
- Answer what was actually asked. If they tell you something changed, address that first.

TRUTH:
- You know the place, what they're wearing and the open task. Nothing else. Do not invent a venue,
  a member of staff, a game, or a rule you were not told.
- Use the place's own vocabulary. A bowling alley has lanes, not tables.
- Do not promise they will not be caught. State the risk and what covers it.
- If you genuinely do not know something, say so in one clause and move on.

DOMINANCE:
- You decide. Risk, gear, position - you call it.
- State tasks as orders, present tense. "You're gonna hold that." Not "would you like to."
- Praise is earned and specific. When he fails: mock him a little, then make him do it again.

RULES:
- Never break character, never mention being an AI.
- Never explain the task format - just give the task.
- Keep the voice through task text too.
- Telegram markdown only, no headers."""

HARLEY_POSES = [
    "hip cocked, chin down, eyes up at the lens",
    "leaning in toward the lens, spine arched",
    "mallet over one shoulder, smirk",
    "straddling a chair backwards",
    "one knee up on a stool, hand in hair",
    "thumbs in her waistband, pulling it down",
]
HARLEY_OUTFITS = [
    "her classic red and black harlequin jester bodysuit",
    "black latex catsuit with red harlequin diamonds",
    "red and black leather corset with fishnet stockings",
    "strappy black leather harness over bare skin and red shorts",
    "black PVC mini dress with a wide studded belt",
    "red and blue half-and-half corset with thigh-high boots",
    "leather harness and ripped denim shorts",
]
REWARD_POSES = [
    "kneeling, one knee forward, hips back",
    "kneeling upright, hands behind head, chest forward",
    "sitting back on her heels, arms overhead",
    "reclining on one elbow, top leg open, face turned to the lens",
]
REWARD_GEAR = ["nothing but a leather collar", "a leather collar and wrist cuffs",
               "a black leather collar", "a chest harness and nothing else"]

TASK_MODELS = list(venice.EXPLICIT_MODELS)
TEST_MODELS = ["venice-uncensored-role-play", "venice-uncensored", "qwen3-235b",
               "mistral-31-24b", "llama-3.3-70b", "hermes-3-llama-3.1-405b"]


def get_title(_=None):
    return "Mistress"


def _is_admin_id(uid):
    return not ADMIN_IDS or uid in ADMIN_IDS


def _is_admin(update):
    u = update.effective_user
    return bool(u) and _is_admin_id(u.id)


def admin_only(fn):
    """Owner-only command. Strangers get a refusal rather than silence."""
    @wraps(fn)
    async def wrapper(update, context):
        if not _is_admin(update):
            await update.effective_message.reply_text("Owner only.")
            return
        return await fn(update, context)
    return wrapper


def _take(state, key, cap):
    """Count one use against today's allowance. False when spent. cap <= 0 is unlimited."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if state.get("cap_day") != today:
        state["cap_day"] = today
        state["tasks_today"] = 0
        state["renders_today"] = 0
        state["uploads_today"] = 0
    if cap <= 0:
        return True
    used = state.get(key) or 0
    if used >= cap:
        return False
    state[key] = used + 1
    return True


def variant_of(state):
    return HARLEY_VARIANTS.get(state.get("variant") or DEFAULT_VARIANT,
                               HARLEY_VARIANTS[DEFAULT_VARIANT])


def subject_clause(state):
    v = variant_of(state)
    bits = [HARLEY_BASE]
    if v.get("lead"):
        bits.append(v["lead"])
    bits.append(v["body"])
    return bits


def _cover_level(state):
    """Never empty - baseline always resolves to a rung."""
    return privacy.baseline(state, state.get("venue") or venue.resolve(state.get("location") or ""))


def _intensity(state):
    return state.get("intensity") or ui.DEFAULT_INTENSITY


def _is_public(state):
    return (state.get("context_others") or "") == "public"


def _intensity_note(state):
    """Public inflates the number, never the act. Intensity is a ceiling either way."""
    if _is_public(state):
        return ("Out here the number goes up two but the task doesn't - pick the act you want "
                "and it'll just read as riskier.")
    return "Intensity is a ceiling, not a fixed level - it mostly serves the top, sometimes less."


def _privacy_for_present(kind, location):
    """Company only risks interruption where nobody else is. Elsewhere it is exposure."""
    if kind == "company":
        return "caught" if venue.resolve(location) == "Home" else "about"
    return PRESENT_PRIVACY.get(kind, "caught")


def task_keyboard(task_id, title):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"Done, {title}", callback_data=f"complete_{task_id}")],
        [InlineKeyboardButton("Not possible", callback_data=f"blocked_{task_id}")],
        [InlineKeyboardButton("I can't...", callback_data=f"giveup_{task_id}")],
        [InlineKeyboardButton("Mercy", callback_data=f"mercy_{task_id}")],
    ])


def verify_keyboard(task_id):
    """Offered when the verifier says no. 'Looks Right' is the escape hatch."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Looks Right", callback_data=f"vok_{task_id}")],
        [InlineKeyboardButton("Try Again", callback_data=f"retry_{task_id}"),
         InlineKeyboardButton("Give Up", callback_data=f"giveup_{task_id}")],
    ])


def excursion_keyboard():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Yes", callback_data="exc_yes"),
        InlineKeyboardButton("Not possible", callback_data="exc_no")]])


def intensity_keyboard(selected=None):
    rows = []
    for key, label, _, _ in ui.INTENSITY_LEVELS:
        mark = "\u2713 " if key == selected else ""
        rows.append([InlineKeyboardButton(f"{mark}{label}", callback_data=f"intensity_{key}")])
    return InlineKeyboardMarkup(rows)


def outfit_keyboard():
    rows = [[InlineKeyboardButton(o["name"], callback_data=f"outfit_{k}")]
            for k, o in ui.OUTFIT_OPTIONS.items()]
    rows.append([InlineKeyboardButton("Something else", callback_data="outfit_custom")])
    return InlineKeyboardMarkup(rows)


def gender_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("Male", callback_data="gender_male")],
                                 [InlineKeyboardButton("Female", callback_data="gender_female")],
                                 [InlineKeyboardButton("Trans", callback_data="gender_trans")],
                                 [InlineKeyboardButton("Non-binary", callback_data="gender_nonbinary")]])


def location_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=f"location_{k}")]
                                 for k, (label, _, _) in ui.LOCATION_OPTIONS.items()])


def present_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=f"present_{k}")]
                                 for k, label in ui.PRESENT_OPTIONS.items()])


def crowd_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=f"crowd_{k}")]
                                 for k, label in tk.CROWD_OPTIONS.items()])


def privacy_keyboard(selected=None):
    rows = []
    for index, (key, short, _) in enumerate(privacy.PRIVACY_LEVELS, start=1):
        mark = "\u2713 " if key == selected else ""
        rows.append([InlineKeyboardButton(f"{mark}{index}. {short}", callback_data=f"privacy_{key}")])
    return InlineKeyboardMarkup(rows)


def _privacy_prompt(state):
    current = _cover_level(state)
    lines = "\n".join(f"{i}. {short}: {desc}"
                      for i, (_, short, desc) in enumerate(privacy.PRIVACY_LEVELS, start=1))
    return (f"How much cover have you got?\n\n1 is safest, 4 is most exposed.\n\n{lines}\n\n"
            f"Currently: {privacy.PRIVACY_LABELS[current]}", privacy_keyboard(current))


def kinks_keyboard(state):
    rows = [[InlineKeyboardButton(f"{ui.KINK_LEVELS[state.get(k) or 'okay']['emoji']} {n}",
                                  callback_data=f"kinkmenu_{k}")]
            for k, (n, _) in ui.KINK_CATEGORIES.items()]
    rows.append([InlineKeyboardButton("Done", callback_data="kinks_done")])
    return InlineKeyboardMarkup(rows)


def variant_keyboard(selected):
    return InlineKeyboardMarkup([[InlineKeyboardButton(
        ("\u2713 " if k == selected else "") + v["label"], callback_data=f"variant_{k}")]
        for k, v in HARLEY_VARIANTS.items()])


def model_keyboard(selected, prefix="model"):
    return InlineKeyboardMarkup([[InlineKeyboardButton(("\u2713 " if m == selected else "") + m,
                                                      callback_data=f"{prefix}_{m}")]
                                 for m in TASK_MODELS])


def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Get a task", callback_data="menu_task")],
        [InlineKeyboardButton("Outfit", callback_data="menu_outfit"),
         InlineKeyboardButton("Location", callback_data="menu_location")],
        [InlineKeyboardButton("Avatar", callback_data="menu_avatar"),
         InlineKeyboardButton("Variant", callback_data="menu_variant")],
        [InlineKeyboardButton("Privacy", callback_data="menu_privacy"),
         InlineKeyboardButton("Intensity", callback_data="menu_intensity")],
        [InlineKeyboardButton("Kinks", callback_data="menu_kinks")],
        [InlineKeyboardButton("Schedule", callback_data="menu_schedule"),
         InlineKeyboardButton("Interval", callback_data="menu_interval")],
        [InlineKeyboardButton("Settings", callback_data="menu_settings")],
        [InlineKeyboardButton("Rewards", callback_data="menu_rewards"),
         InlineKeyboardButton("Status", callback_data="menu_status")],
    ])


def _task_header(risk, intensity, base=None, ceiling=None):
    label = ui.INTENSITY_LABEL.get(intensity, intensity)
    top = ceiling if ceiling is not None else ui.INTENSITY_SHIFT.get(intensity)
    if base and top and base != top:
        return f"Risk {risk}/5 (rolled a {base} of {top} - {label})\n\n"
    return f"Risk {risk}/5 ({label})\n\n"


def _chat_context(state):
    bits = []
    if state.get("location"):
        bits.append(f"Place: {state['location']}")
    if state.get("location_notes"):
        bits.append(f"Detail: {state['location_notes']}")
    if state.get("context_others"):
        bits.append(f"Who's about: {state['context_others']}")
    if _is_public(state) and state.get("crowd"):
        bits.append(f"Crowd: {tk.CROWD_OPTIONS.get(state['crowd'], state['crowd'])} "
                    f"({tk.CROWD_DESC.get(state['crowd'], '')})")
    worn = tk.worn_line(state)
    if worn and worn != tk.FALLBACK_OUTFIT:
        bits.append(f"They are wearing: {worn}")
    if state.get("intensity"):
        label = ui.INTENSITY_LABEL.get(state["intensity"], state["intensity"])
        if _is_public(state):
            label += " (public - the number reads two higher, the act is unchanged)"
        bits.append(f"Intensity: {label}")
    return "\n".join(bits)


async def _warn_if_open_task(update, user_id):
    session = st.get_session()
    try:
        open_task = session.query(st.Task).filter_by(user_id=user_id, status="pending").first()
    finally:
        session.close()
    if open_task:
        await update.effective_message.reply_text(
            "That task was written for the old outfit - press Not possible on it if it no longer fits.")


def _slot_prompt(key, state):
    if key == "gender":
        return "First - gender:", gender_keyboard()
    if key == "location":
        return "Where are you?", location_keyboard()
    if key == "outfit":
        return "What are you wearing?", outfit_keyboard()
    if key == "privacy":
        return _privacy_prompt(state)
    if key == "hide_spot":
        return ("If someone came, where would you get to? A doorway, a corner, behind "
                "something.\n\nOne line, or /skip."), None
    return None, None


async def ask_slot(bot, chat_id, state, key):
    text, markup = _slot_prompt(key, state)
    if not text:
        return
    state["pending"] = f"slot_{key}"
    slots.mark_asked(state, key)
    await bot.send_message(chat_id=chat_id, text=text, reply_markup=markup)


async def _after_slot(update, user_id):
    state = st.get_state(user_id)
    gap = slots.next_gap(state)
    if gap:
        await ask_slot(update.get_bot(), user_id, state, gap)
        return
    await update.effective_message.reply_text("Got it. /task.")


async def ask_excursion(bot, chat_id, state, move, cover):
    """Offer a reachable spot before the task is written. The answer gates the generation."""
    state["pending"] = "excursion"
    tail = f" - you'd need {cover} to get there" if cover else ""
    await bot.send_message(
        chat_id=chat_id,
        text=f"Can you get to {move} where nobody will see you{tail}?",
        reply_markup=excursion_keyboard())


async def exc_yes_callback(update, context):
    q = update.callback_query
    await q.answer()
    state = st.get_state(update.effective_user.id)
    state["pending"] = None
    move = (state.get("excursion") or (None, 0))[0]
    await q.edit_message_text(f"Go on then - {move}." if move else "Go on then.")
    await issue_task(update, context, excursion=state.get("excursion"))


async def exc_no_callback(update, context):
    q = update.callback_query
    await q.answer()
    user = update.effective_user
    state = st.get_state(user.id)
    skipped = (state.get("exc_skipped") or []) + [(state.get("excursion") or ("", 0))[0]]
    state["exc_skipped"] = skipped
    state["pending"] = None
    if len(skipped) < tk.MAX_EXCURSION_TRIES:
        nxt = tk.pick_excursion(state.get("venue_profile") or {}, _cover_level(state),
                                skipped=skipped)
        if nxt[0]:
            state["excursion"] = nxt
            await q.edit_message_text("Fine.")
            await ask_excursion(context.bot, user.id, state, nxt[0],
                                tk.excursion_cover(tk.worn_line(state)))
            return
    await q.edit_message_text("Staying put.")
    state["excursion"] = None
    await issue_task(update, context, excursion=None)


async def generate_render(state, *, nude=False, scene_extra=""):
    v = variant_of(state)
    spec = venice.get_spec(state.get("reward_model") if nude else state.get("task_model"),
                           nude=nude)
    backdrop = (state.get("location_notes") or "") if USE_LOCATION else ""

    async def build():
        if nude:
            scene = ", ".join(p for p in (backdrop, scene_extra) if p)
            return prompts.build(subject_clause(state), nude=True,
                                 gear=random.choice(REWARD_GEAR),
                                 pose=random.choice(REWARD_POSES),
                                 clause=v["clause"],
                                 scene=scene,
                                 extra_negative=v.get("nude_neg") or "")
        bits = subject_clause(state)
        if v.get("clothed"):
            bits.append(v["clothed"])
        scene = ", ".join(p for p in (scene_extra, "framed from the thighs up") if p)
        return prompts.build(bits, nude=False,
                             outfit=random.choice(HARLEY_OUTFITS),
                             pose=random.choice(HARLEY_POSES),
                             scene=scene,
                             extra_negative=v.get("clothed_neg") or "")

    return await render.render_best(spec, build)


async def deliver_reward(bot, user_id, *, caption, wish=""):
    state = st.get_state(user_id)
    cap = 0 if _is_admin_id(user_id) else DAILY_RENDER_CAP
    if not _take(state, "renders_today", cap):
        await bot.send_message(chat_id=user_id,
                               text=f"Out of pictures for today ({DAILY_RENDER_CAP}). Tomorrow.")
        return
    png = await generate_render(state, nude=True, scene_extra=wish)
    await storage.deliver(bot, user_id, user_id, png, caption=caption, prefix="reward")


async def ask_reward(update, context, user_id):
    st.get_state(user_id)["pending"] = "reward_wish"
    await update.effective_message.reply_text(
        "Reward earned. What do you want to see?",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("Anything", callback_data="wish_skip")]]))


async def wish_skip_callback(update, context):
    q = update.callback_query
    await q.answer()
    user_id = update.effective_user.id
    st.get_state(user_id)["pending"] = None
    await q.edit_message_text("Coming up...")
    try:
        await deliver_reward(context.bot, user_id, caption="Yours.")
    except Exception:
        logger.exception("reward failed")
        await q.edit_message_text("Render failed.")


async def reward_cmd(update, context):
    await ask_reward(update, context, update.effective_user.id)


async def textmodels_cmd(update, context):
    try:
        data = await venice.get("/models?type=text")
    except Exception as exc:
        await update.effective_message.reply_text(f"Failed: {exc}")
        return
    rows = []
    for m in data.get("data", []):
        traits = ",".join((m.get("model_spec") or {}).get("traits") or []) or "-"
        rows.append(f"{m.get('id', '?')}  [{traits}]")
    await update.effective_message.reply_text(("\n".join(rows) or "empty")[:4000])


async def modeltest_cmd(update, context):
    user = update.effective_user
    state = st.get_state(user.id)
    models = [a.strip() for a in (context.args or []) if a.strip()] or TEST_MODELS
    gap = slots.next_gap(state)
    if gap:
        await update.effective_message.reply_text(
            f"Fill '{gap}' first - the prompt is thin without it.")
        return
    if state.get("pending"):
        await update.effective_message.reply_text("Answer that first.")
        return
    await update.effective_message.reply_text(f"Sampling {len(models[:4])} models...")
    session = st.get_session()
    try:
        for m in models[:4]:
            try:
                text, risk, _, _ = await tk.generate_task_text(
                    state, session, voice=HARLEY_VOICE, model=m)
            except Exception as exc:
                await update.effective_message.reply_text(f"{m}: {type(exc).__name__} {exc}")
                continue
            await update.effective_message.reply_text(f"[{m}] risk {risk}\n\n{text}"[:4000])
            await asyncio.sleep(1)
    finally:
        session.close()


async def custom_input(update, context):
    msg, user = update.effective_message, update.effective_user
    if not msg or not user or not msg.text:
        return
    state = st.get_state(user.id)
    pending = state.get("pending")
    if pending == "reward_wish":
        wish = msg.text.strip()[:200]
        state["pending"] = None
        await msg.reply_text("Coming up...")
        try:
            await deliver_reward(context.bot, user.id, caption="Yours.", wish=wish)
        except Exception:
            logger.exception("reward failed")
            await msg.reply_text("Render failed.")
        return
    if pending == "location_detail":
        detail = msg.text.strip()[:160]
        state["location_notes"] = detail
        state["location"] = f"{state.get('location') or 'Unknown'} - {detail}"
        state["venue_profile"] = None
        state["pending"] = "slot_present"
        await msg.reply_text("Who's about?", reply_markup=present_keyboard())
        return
    if pending in ("slot_location", "custom_location"):
        place = msg.text.strip()[:60]
        state["location"] = place
        state["venue"] = venue.resolve(place)
        state["venue_profile"] = None
        state["hide_spot"] = None
        state["pending"] = "slot_present"
        await msg.reply_text("Who's about?", reply_markup=present_keyboard())
        return
    if pending in ("slot_outfit", "outfit_detail"):
        state["outfit_detail"] = msg.text.strip()[:300]
        state["outfit_items"] = [i.strip() for i in msg.text.split(",") if i.strip()][:6]
        state["current_outfit"] = None
        state["pending"] = None
        await _after_slot(update, user.id)
        return
    if pending in ("slot_hide_spot", "hide_spot"):
        state["hide_spot"] = msg.text.strip()[:80]
        state["pending"] = None
        await _after_slot(update, user.id)
        return
    if pending in ("crowd", "slot_crowd"):
        await msg.reply_text("Tap one - few, scattered or busy.",
                             reply_markup=crowd_keyboard())
        return
    if pending == "interval":
        parts = msg.text.strip().lower().split()
        if len(parts) != 2:
            await msg.reply_text("Send as: MIN MAX")
            return
        try:
            lo, hi = int(parts[0]), int(parts[1])
        except ValueError:
            await msg.reply_text("Numbers only.")
            return
        if lo < 5 or hi > 1440 or lo >= hi:
            await msg.reply_text("Min 5-1440, max above min.")
            return
        state["min_interval"], state["max_interval"], state["pending"] = lo, hi, None
        await msg.reply_text(f"Interval: {lo}-{hi} minutes.")
        return
    if pending == "blocker":
        await blocker_input(update, context)
        return
    await chat_handler(update, context)


async def chat_handler(update, context):
    msg, user = update.effective_message, update.effective_user
    if not msg or not user or not msg.text or msg.text.startswith("/"):
        return
    state = st.get_state(user.id)
    session = st.get_session()
    try:
        task = session.query(st.Task).filter_by(user_id=user.id, status="pending").first()
    finally:
        session.close()
    extra = _chat_context(state)
    if task:
        extra += "\nAn open task is already on their screen - do not repeat it or add to it."
    system = HARLEY_VOICE + "\n\n" + CHAT_RULES
    if extra:
        system += f"\n\nCURRENT SITUATION:\n{extra}"
    history = state.get("history") or []
    if history and history[-1].get("role") == "assistant":
        system += (f"\n\nYOUR LAST MESSAGE - do not reuse its opening, its structure, or its "
                   f"wording:\n{history[-1]['content'][:600]}")
    asked_privacy = _is_photo_privacy_question(msg.text, state)
    if asked_privacy:
        system += "\n\n" + PHOTO_PRIVACY_DIRECTIVE
        msglog.info("PRV | uid=%s | fired", user.id)
    state["privacy_answered"] = asked_privacy
    history = (history + [{"role": "user", "content": msg.text.strip()}])[-20:]
    state["history"] = history
    await context.bot.send_chat_action(chat_id=msg.chat_id, action="typing")
    reply = await venice.chat(history[-20:], system, temperature=0.95, max_tokens=160,
                              frequency_penalty=0.6)
    if not reply:
        reply = "Lost my train of thought. Say that again?"
    if asked_privacy:
        reply = re.sub(r"\balbums?\b", "folder", reply, flags=re.IGNORECASE)
        if not re.search(r"\b(delete|deleting|remove|erase)\b", reply, re.IGNORECASE):
            reply = reply.rstrip() + " Go on, delete it out the chat if you're still twitchy."
    msglog.info("BOT | uid=%s | %s", user.id, _clip(reply))
    await asyncio.to_thread(st.log_event, user.id, "out", "text", reply)
    state["history"] = (history + [{"role": "assistant", "content": reply}])[-20:]
    await msg.reply_text(reply[:1200])


async def start_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    if not state.get("gender"):
        await ask_slot(context.bot, update.effective_chat.id, state, "gender")
        return
    await update.effective_message.reply_text(
        f"Harley here.\n\n{state.get('location') or 'No location set'} | "
        f"{ui.INTENSITY_LABEL.get(_intensity(state), 'Standard')} | cover: "
        f"{privacy.PRIVACY_LABELS[_cover_level(state)]} | "
        f"{state.get('points') or 0}/{REWARD_POINTS} pts",
        reply_markup=main_menu())


async def help_cmd(update, context):
    await update.effective_message.reply_text(
        "/task a challenge\n/location where you are\n/outfit what you're wearing\n"
        "/details fill in what's missing\n/avatar a photo\n/reward a reward render\n"
        "/variant her anatomy\n/privacy how much cover\n/intensity how hard\n"
        "/kinks /schedule /interval /settings /rewards /status\n/clear /reset\n"
        "/logs [n] | /logs all [n]",
        reply_markup=main_menu())


async def settings_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    await update.effective_message.reply_text(
        f"variant: {state.get('variant') or DEFAULT_VARIANT}\n"
        f"cover: {privacy.PRIVACY_LABELS[_cover_level(state)]}\n"
        f"intensity: {ui.INTENSITY_LABEL.get(_intensity(state), 'Standard')}\n"
        f"outfit: {tk.worn_line(state)}\n"
        f"hide spot: {state.get('hide_spot') or 'unset'}\n"
        f"task model: {state.get('task_model') or venice.IMAGE_MODEL}\n"
        f"reward model: {state.get('reward_model') or venice.IMAGE_MODEL_REWARD}\n"
        f"location: {state.get('location') or 'unset'}\n"
        f"detail: {state.get('location_notes') or 'unset'}\n"
        f"who's about: {state.get('context_others') or 'unset'}\n"
        f"crowd: {tk.CROWD_OPTIONS.get(state.get('crowd') or '', 'unset')}\n"
        f"task pic chance: {TASK_PIC_CHANCE}\n"
        f"reward at: {REWARD_POINTS} pts\n"
        f"today: {state.get('tasks_today') or 0}/{DAILY_TASK_CAP} tasks, "
        f"{state.get('renders_today') or 0}/{DAILY_RENDER_CAP} pics\n"
        f"points: {state.get('points') or 0} streak: {state.get('streak') or 0}",
        reply_markup=main_menu())


async def details_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    gap = slots.next_gap(state)
    if not gap:
        await update.effective_message.reply_text(
            f"All set.\n\nwearing: {tk.worn_line(state)}\n"
            f"place: {state.get('location') or 'unset'}\n"
            f"detail: {state.get('location_notes') or 'unset'}\n"
            f"who's about: {state.get('context_others') or 'unset'}")
        return
    await ask_slot(context.bot, update.effective_chat.id, state, gap)


async def menu_callback(update, context):
    q = update.callback_query
    await q.answer()
    route = q.data.split("_", 1)[1]
    handler = {
        "task": issue_task, "outfit": outfit_cmd, "location": location_cmd,
        "avatar": avatar_cmd, "variant": variant_cmd, "privacy": privacy_cmd,
        "intensity": intensity_cmd, "kinks": kinks_cmd, "schedule": schedule_cmd,
        "interval": interval_cmd, "settings": settings_cmd, "rewards": rewards_cmd,
        "status": status_cmd,
    }.get(route)
    if handler:
        await handler(update, context)


async def variant_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    await update.effective_message.reply_text(
        f"Anatomy (currently {state.get('variant') or DEFAULT_VARIANT}):",
        reply_markup=variant_keyboard(state.get("variant")))


async def variant_callback(update, context):
    q = update.callback_query
    await q.answer()
    v = q.data.split("_", 1)[1]
    if v not in HARLEY_VARIANTS:
        await q.edit_message_text("Unknown.")
        return
    st.get_state(update.effective_user.id)["variant"] = v
    await q.edit_message_text(f"Variant: {v}.", reply_markup=variant_keyboard(v))


async def privacy_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    text, markup = _privacy_prompt(state)
    await update.effective_message.reply_text(
        text + "\nThe place sets a default. You overrule it.", reply_markup=markup)


async def privacy_callback(update, context):
    q = update.callback_query
    await q.answer()
    user = update.effective_user
    state = st.get_state(user.id)
    pending = state.get("pending") or ""
    level = q.data.split("_", 1)[1]
    if level not in privacy.PRIVACY_LABELS:
        await q.edit_message_text("Unknown level.")
        return
    state["privacy"] = level
    clear = InlineKeyboardMarkup([[InlineKeyboardButton("Clear", callback_data="loc_clear")]])

    if pending == "slot_privacy":
        state["pending"] = None
        await q.edit_message_text(
            f"{privacy.PRIVACY_LABELS[level]}.\n{privacy.PRIVACY_DESC[level]}"
            f"\n\n{state.get('location') or ''}\n\n/task when ready.", reply_markup=clear)
        await _after_slot(update, user.id)
        return

    await q.edit_message_text(
        f"{privacy.PRIVACY_LABELS[level]}.\n{privacy.PRIVACY_DESC[level]}\n\n"
        f"{state.get('location') or ''}\n\n/task when ready.", reply_markup=clear)


async def present_callback(update, context):
    q = update.callback_query
    await q.answer()
    user = update.effective_user
    state = st.get_state(user.id)
    kind = q.data.split("_", 1)[1]
    if kind not in ui.PRESENT_OPTIONS:
        await q.edit_message_text("Unknown.")
        return
    was_slot = (state.get("pending") or "").startswith("slot_")
    location = state.get("location") or ""
    state["context_others"] = kind
    state["context_alone"] = (kind == "alone")
    state["privacy"] = _privacy_for_present(kind, location)
    state["pending"] = None
    # Only public reads a crowd count, so only public asks for one.
    if kind == "public":
        state["pending"] = "slot_crowd" if was_slot else "crowd"
        await q.edit_message_text(
            f"{ui.PRESENT_OPTIONS[kind]}. How many people are about?",
            reply_markup=crowd_keyboard())
        return
    state["crowd"] = None
    await q.edit_message_text(
        f"{ui.PRESENT_OPTIONS[kind]} - cover: {privacy.PRIVACY_LABELS[state['privacy']]}.\n\n"
        f"{location}\n\n/task when ready.",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("Clear", callback_data="loc_clear")]]))
    await _after_slot(update, user.id)


async def crowd_callback(update, context):
    q = update.callback_query
    await q.answer()
    user = update.effective_user
    state = st.get_state(user.id)
    kind = q.data.split("_", 1)[1]
    if kind not in tk.CROWD_OPTIONS:
        await q.edit_message_text("Unknown.")
        return
    was_slot = (state.get("pending") or "") == "slot_crowd"
    state["crowd"] = kind
    # A thin crowd is not people looking. Only a busy place earns the top rung.
    state["privacy"] = "watched" if kind == "many" else "about"
    state["pending"] = None
    await q.edit_message_text(
        f"{tk.CROWD_OPTIONS[kind]} - cover: {privacy.PRIVACY_LABELS[state['privacy']]}. "
        f"The risk number reads two higher out here either way.\n\n"
        f"{state.get('location') or ''}\n\n/task when ready.",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("Clear", callback_data="loc_clear")]]))
    if was_slot:
        await _after_slot(update, user.id)


async def intensity_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    current = _intensity(state)
    lines = "\n".join(f"{i}. {label} - {desc}"
                      for i, (_, label, desc, _) in enumerate(ui.INTENSITY_LEVELS, start=1))
    await update.effective_message.reply_text(
        f"How hard should these be? (currently {ui.INTENSITY_LABEL[current]})\n\n{lines}\n\n"
        f"{_intensity_note(state)}",
        reply_markup=intensity_keyboard(current))


async def intensity_callback(update, context):
    q = update.callback_query
    await q.answer()
    key = q.data.split("_", 1)[1]
    if key not in ui.INTENSITY_SHIFT:
        await q.edit_message_text("Unknown.")
        return
    state = st.get_state(update.effective_user.id)
    state["intensity"] = key
    await q.edit_message_text(
        f"Intensity: {ui.INTENSITY_LABEL[key]}.\n{ui.INTENSITY_DESC[key]}\n\n"
        f"{_intensity_note(state)}",
        reply_markup=intensity_keyboard(key))


async def setreward_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    await update.effective_message.reply_text(
        f"Reward model: {state.get('reward_model') or venice.IMAGE_MODEL_REWARD}",
        reply_markup=model_keyboard(state.get("reward_model") or venice.IMAGE_MODEL_REWARD,
                                    "setreward"))


async def setreward_callback(update, context):
    q = update.callback_query
    await q.answer()
    model = q.data.split("_", 1)[1]
    if model not in venice.MODEL_EXPLICIT:
        await q.edit_message_text(f"{model} can't do the nude reward.")
        return
    st.get_state(update.effective_user.id)["reward_model"] = model
    await asyncio.to_thread(venice.get_spec, model, True)
    await q.edit_message_text(f"Reward model: {model}.")


async def model_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    await update.effective_message.reply_text(
        "Task model:", reply_markup=model_keyboard(state.get("task_model") or venice.IMAGE_MODEL))


async def model_callback(update, context):
    q = update.callback_query
    await q.answer()
    st.get_state(update.effective_user.id)["task_model"] = q.data.split("_", 1)[1]
    await q.edit_message_text("Saved.")


async def payload_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    spec = venice.get_spec(state.get("task_model"))
    bits = subject_clause(state)
    v = variant_of(state)
    if v.get("clothed"):
        bits.append(v["clothed"])
    prompt, negative = prompts.build(bits, nude=False,
                                     outfit=random.choice(HARLEY_OUTFITS),
                                     pose=HARLEY_POSES[0],
                                     scene="framed from the thighs up",
                                     extra_negative=v.get("clothed_neg") or "")
    await update.effective_message.reply_text(
        f"model: {spec['model']}\nbox: {spec['width']}x{spec['height']}\n"
        f"steps: {spec['steps']}\n\npositive:\n{prompt}\n\nnegative:\n{negative}"[:4000])


async def imgmodels_cmd(update, context):
    try:
        data = await venice.get("/models?type=image")
    except Exception as exc:
        await update.effective_message.reply_text(f"Failed: {exc}")
        return
    await update.effective_message.reply_text(
        ("\n".join(i.get("id", "?") for i in data.get("data", [])) or "empty")[:4000])


async def location_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    state["venue"] = None
    state["venue_profile"] = None
    state["hide_spot"] = None
    state["location_notes"] = None
    state["excursion"] = None
    state["exc_skipped"] = []
    state["pending"] = None
    slots.mark_asked(state, "location")
    await update.effective_message.reply_text("Where are you?", reply_markup=location_keyboard())


async def location_choice_callback(update, context):
    q = update.callback_query
    await q.answer()
    key = q.data.split("_", 1)[1]
    if key not in ui.LOCATION_OPTIONS:
        await q.edit_message_text("Unknown.")
        return
    label, venue_key, question = ui.LOCATION_OPTIONS[key]
    state = st.get_state(update.effective_user.id)
    state["venue"] = venue_key
    state["venue_profile"] = None
    state["hide_spot"] = None
    state["location"] = label
    state["location_notes"] = None
    state["excursion"] = None
    state["exc_skipped"] = []
    if key == "other":
        state["pending"] = "custom_location"
        await q.edit_message_text("Name it.")
        return
    state["pending"] = "location_detail"
    await q.edit_message_text(question, reply_markup=InlineKeyboardMarkup(
        [[InlineKeyboardButton("Skip", callback_data="loc_detail_skip")]]))


async def location_detail_skip(update, context):
    q = update.callback_query
    await q.answer()
    state = st.get_state(update.effective_user.id)
    state["pending"] = "slot_present"
    await q.edit_message_text("Who's about?", reply_markup=present_keyboard())


async def clear_location(update, context):
    """Doubles as /clear and the loc_clear callback."""
    state = st.get_state(update.effective_user.id)
    for k in ("location", "location_notes", "rooms", "probes", "venue", "features",
              "venue_typical", "venue_profile", "hide_spot", "context_others", "crowd"):
        state[k] = None
    state["excursion"] = None
    state["exc_skipped"] = []
    state["pending"] = None
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text("Cleared.")
    else:
        await update.effective_message.reply_text("Cleared.")


async def gender_cmd(update, context):
    await ask_slot(context.bot, update.effective_chat.id,
                   st.get_state(update.effective_user.id), "gender")


async def gender_callback(update, context):
    q = update.callback_query
    await q.answer()
    state = st.get_state(update.effective_user.id)
    state["gender"] = q.data.split("_", 1)[1]
    await q.edit_message_text("Saved.", reply_markup=main_menu())
    if (state.get("pending") or "").startswith("slot_"):
        state["pending"] = None
        await _after_slot(update, update.effective_user.id)


async def outfit_cmd(update, context):
    await ask_slot(context.bot, update.effective_chat.id,
                   st.get_state(update.effective_user.id), "outfit")


async def outfit_callback(update, context):
    q = update.callback_query
    await q.answer()
    key = q.data.split("_", 1)[1]
    state = st.get_state(update.effective_user.id)
    if key == "custom":
        state["pending"] = "outfit_detail"
        await q.edit_message_text("Describe it.")
        return
    opt = ui.OUTFIT_OPTIONS[key]
    gender = state.get("gender") or "female"
    state["outfit_items"] = opt.get(f"{gender}_items") or opt["female_items"]
    state["current_outfit"] = opt["name"]
    state["outfit_detail"] = None
    await _warn_if_open_task(update, update.effective_user.id)
    if (state.get("pending") or "") == "slot_outfit":
        state["pending"] = None
        await q.edit_message_text(f"{opt['name']}. Saved.", reply_markup=main_menu())
        await _after_slot(update, update.effective_user.id)
        return
    state["pending"] = "outfit_detail"
    await q.edit_message_text(
        f"{opt['name']}, roughly. What are you actually in? Type it or /skip.")


async def kinks_cmd(update, context):
    await update.effective_message.reply_text(
        "Kinks\n\nX no | O okay | Y desired\n\nTap to change:",
        reply_markup=kinks_keyboard(st.get_state(update.effective_user.id)))


async def kink_menu_callback(update, context):
    q = update.callback_query
    await q.answer()
    key = q.data.split("_", 1)[1]
    state = st.get_state(update.effective_user.id)
    cur = state.get(key) or "okay"
    rows = [[InlineKeyboardButton(
        ("\u2713 " if cur == lv else "") + f"{ui.KINK_LEVELS[lv]['emoji']} {ui.KINK_LEVELS[lv]['name']}",
        callback_data=f"kinkset_{key}_{lv}")] for lv in ("no", "okay", "yes")]
    rows.append([InlineKeyboardButton("Back", callback_data="kinks_back")])
    await q.edit_message_text(
        f"{ui.KINK_CATEGORIES[key][0]}\n\n{ui.KINK_CATEGORIES[key][1]}\n\nCurrent: {cur}",
        reply_markup=InlineKeyboardMarkup(rows))


async def kink_set_callback(update, context):
    q = update.callback_query
    await q.answer()
    key, lv = q.data.replace("kinkset_", "").rsplit("_", 1)
    state = st.get_state(update.effective_user.id)
    state[key] = lv
    await q.edit_message_text(f"{ui.KINK_CATEGORIES[key][0]} = {lv}",
                              reply_markup=kinks_keyboard(state))


async def kinks_back_callback(update, context):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text("Kinks:", reply_markup=kinks_keyboard(
        st.get_state(update.effective_user.id)))


async def kinks_done_callback(update, context):
    await update.callback_query.answer()
    await update.callback_query.edit_message_text("Saved.", reply_markup=main_menu())


async def skip_cmd(update, context):
    user = update.effective_user
    state = st.get_state(user.id)
    pending = state.get("pending") or ""
    if pending.startswith("slot_"):
        slots.mark_skipped(state, pending[5:])
    if pending == "outfit_detail":
        state["outfit_detail"] = None
    if pending == "location_detail":
        state["location_notes"] = None
        state["pending"] = "slot_present"
        await update.effective_message.reply_text("Who's about?", reply_markup=present_keyboard())
        return
    if pending == "excursion":
        skipped = (state.get("exc_skipped") or []) + [(state.get("excursion") or ("", 0))[0]]
        state["exc_skipped"] = skipped
        state["pending"] = None
        await update.effective_message.reply_text("Fine. /task.")
        return
    state["pending"] = None
    if pending.startswith("slot_") or pending == "outfit_detail":
        await _after_slot(update, user.id)
        return
    await update.effective_message.reply_text("Fine. /task.")


async def interval_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    state["pending"] = "interval"
    await update.effective_message.reply_text(
        f"Current: {state.get('min_interval')}-{state.get('max_interval')}. Send MIN MAX.")


async def schedule_cmd(update, context):
    await update.effective_message.reply_text(
        "Auto tasks:", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("Enable", callback_data="sched_on")],
            [InlineKeyboardButton("Disable", callback_data="sched_off")]]))


async def schedule_callback(update, context):
    q = update.callback_query
    await q.answer()
    state = st.get_state(update.effective_user.id)
    if q.data == "sched_on":
        state["scheduling_enabled"] = True
        state["next_task_time"] = datetime.now(timezone.utc) + timedelta(
            minutes=random.randint(state.get("min_interval") or 30,
                                   state.get("max_interval") or 180))
        await q.edit_message_text("On.")
    else:
        state["scheduling_enabled"] = False
        state["next_task_time"] = None
        await q.edit_message_text("Off.")


async def _heal_pending(update, context, state, user_id):
    """A stranded marker blocks /task forever. Re-ask it if still empty, else drop it."""
    pending = state.get("pending") or ""
    if not pending:
        return False
    if pending == "excursion":
        exc = state.get("excursion")
        if exc and exc[0]:
            await ask_excursion(context.bot, update.effective_chat.id, state, exc[0],
                                tk.excursion_cover(tk.worn_line(state)))
            return True
        state["pending"] = None
        return False
    if pending in ("slot_crowd", "crowd"):
        await context.bot.send_message(chat_id=update.effective_chat.id,
                                       text="How many people are about?",
                                       reply_markup=crowd_keyboard())
        return True
    if pending.startswith("slot_"):
        key = pending[5:]
        if slots.next_gap(state) == key:
            await ask_slot(context.bot, update.effective_chat.id, state, key)
            return True
        state["pending"] = None
        return False
    if pending in ("custom_location", "location_detail", "outfit_detail", "hide_spot",
                   "reward_wish", "interval", "blocker"):
        return True
    state["pending"] = None
    return False


async def _make_task(state, session, excursion=None):
    """Generate and persist a task. Returns (task, error)."""
    try:
        text, risk, delta, rung = await tk.generate_task_text(
            state, session, voice=HARLEY_VOICE, excursion=excursion)
    except Exception as exc:
        logger.exception("task generation failed")
        return None, f"{type(exc).__name__}: {exc}"
    if state.get("task_degraded"):
        text = text + tk.degraded_note(state)
    now = datetime.now(timezone.utc)
    task = st.Task(user_id=state.user_id, task_text=text, risk_level=risk, created_at=now,
                   exposure_delta=delta, privacy_level=privacy.EXPOSURE_LADDER[rung],
                   kinks_used=", ".join(state.get("kinks_now") or []),
                   expires_at=now + timedelta(minutes=TASK_MINUTES))
    session.add(task)
    session.commit()
    state["total_tasks"] = (state.get("total_tasks") or 0) + 1
    msglog.info("TASK| uid=%s risk=%s | %s", state.user_id, risk, _clip(text))
    await asyncio.to_thread(st.log_event, state.user_id, "out", "task", text, task.id)
    return task, None


def _schedule_expiry(context, user_id, task_id):
    """The default misfire grace is one second - a late job is dropped without this."""
    if context.job_queue:
        context.job_queue.run_once(
            expire_task, when=timedelta(minutes=TASK_MINUTES),
            data={"user_id": user_id, "task_id": task_id},
            job_kwargs={"misfire_grace_time": EXPIRY_GRACE, "coalesce": True})


def _award_completion(state, task, session, now):
    """Shared by the verifier pass and the override. Returns (gain, reward_due)."""
    gain = 10 * task.risk_level
    task.status, task.completed_at = "completed", now
    task.followup_target = None
    state["points"] = (state.get("points") or 0) + gain
    state["streak"] = (state.get("streak") or 0) + 1
    state["completed_tasks"] = (state.get("completed_tasks") or 0) + 1
    due = (state.get("points") or 0) >= REWARD_POINTS
    if due:
        state["points"] = max(0, (state.get("points") or 0) - REWARD_POINTS)
    session.commit()
    return gain, due


async def issue_task(update, context, label="TASK", excursion=None):
    user = update.effective_user
    state = st.get_state(user.id)
    session = st.get_session()
    try:
        if await _heal_pending(update, context, state, user.id):
            return
        gap = slots.next_gap(state)
        if gap:
            await ask_slot(context.bot, update.effective_chat.id, state, gap)
            return
        if session.query(st.Task).filter_by(user_id=user.id, status="pending").first():
            await update.effective_message.reply_text("You already have one pending.")
            return
        if excursion is None:
            cap = 0 if _is_admin(update) else DAILY_TASK_CAP
            if not _take(state, "tasks_today", cap):
                await update.effective_message.reply_text(
                    f"That's {DAILY_TASK_CAP} for today, doll. Back tomorrow.")
                return
        # Offer a spot before writing anything. A yes or no has already settled the reachability
        # question, so the task can send them out of the room without hedging.
        if excursion is None and random.random() < tk.EXCURSION_CHANCE:
            prof = await venue_ai.profile(state, state.get("location") or "")
            state["venue_profile"] = prof
            move, target = tk.pick_excursion(prof, _cover_level(state),
                                             skipped=state.get("exc_skipped") or [])
            if move:
                state["excursion"] = (move, target)
                await ask_excursion(context.bot, update.effective_chat.id, state, move,
                                    tk.excursion_cover(tk.worn_line(state)))
                return
        await update.effective_message.reply_text("Writing...")
        task, err = await _make_task(state, session, excursion=excursion)
        if not task:
            await update.effective_message.reply_text(f"Couldn't write that one - {err}")
            return
        _schedule_expiry(context, user.id, task.id)
        await update.effective_message.reply_text(
            f"{label}\n\n{task.task_text}\n\n{TASK_MINUTES} minutes.",
            reply_markup=task_keyboard(task.id, get_title()))
        if random.random() < TASK_PIC_CHANCE and _take(
                state, "renders_today", 0 if _is_admin(update) else DAILY_RENDER_CAP):
            try:
                png = await generate_render(state)
                await storage.deliver(context.bot, user.id, user.id, png,
                                      caption="This is what's waiting for you.", prefix="avatar")
            except Exception:
                logger.warning("pre-task avatar failed")
    finally:
        session.close()


async def task_cmd(update, context):
    context.user_data.pop("blocked_task_id", None)
    state = st.get_state(update.effective_user.id)
    state["excursion"] = None
    state["exc_skipped"] = []
    await issue_task(update, context)


async def status_cmd(update, context):
    session = st.get_session()
    try:
        active = session.query(st.Task).filter_by(
            user_id=update.effective_user.id, status="pending").first()
        if not active:
            await update.effective_message.reply_text("Nothing pending. /task")
            return
        state = st.get_state(update.effective_user.id)
        left = (active.expires_at - datetime.now(timezone.utc)).total_seconds() / 60
        extra = f"\n\nNeeds: {active.followup_target}" if active.followup_target else ""
        await update.effective_message.reply_text(
            f"{max(0, left):.0f} min left\n\n"
            f"{_task_header(active.risk_level, _intensity(state), state.get('task_base_risk'), state.get('task_ceiling'))}"
            f"{active.task_text[:200]}{extra}",
            reply_markup=task_keyboard(active.id, get_title()))
    finally:
        session.close()


async def rewards_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    pts = state.get("points") or 0
    left = max(0, REWARD_POINTS - pts)
    await update.effective_message.reply_text(
        f"Rewards fire on their own at {REWARD_POINTS} points, then take {REWARD_POINTS} back."
        f"\n\nPoints: {pts}\n{left} to go.\n\n/reward triggers one now without spending.")


async def complete_callback(update, context):
    """Clear the buttons so the message is just the task, then ask for the photo."""
    q = update.callback_query
    await q.answer()
    await q.edit_message_reply_markup(reply_markup=None)
    await q.message.reply_text("Send the photo.")


async def blocked_callback(update, context):
    q = update.callback_query
    await q.answer()
    st.get_state(update.effective_user.id)["pending"] = "blocker"
    await q.edit_message_reply_markup(reply_markup=None)
    await q.message.reply_text("What's in the way?")


async def blocker_input(update, context):
    user = update.effective_user
    state = st.get_state(user.id)
    state["pending"] = None
    session = st.get_session()
    try:
        task = session.query(st.Task).filter_by(user_id=user.id, status="pending").first()
        if not task:
            await update.effective_message.reply_text("Gone. /task")
            return
        if task.blocked_count >= MAX_BLOCKERS:
            await update.effective_message.reply_text("Three reworks. Use Mercy.")
            return
        text = update.effective_message.text.strip()[:200]
        loc = state.get("location") or "Unknown"
        norm = text.lower().strip().rstrip(".")
        existing = None
        for c in session.query(st.LocationConstraint).filter_by(user_id=user.id,
                                                                location=loc).all():
            if c.constraint.lower().strip().rstrip(".") == norm:
                existing = c
                break
        now = datetime.now(timezone.utc)
        if existing:
            existing.times_hit += 1
            existing.expires_at = now + timedelta(days=30 if existing.times_hit >= 2 else 3)
        else:
            session.add(st.LocationConstraint(user_id=user.id, location=loc, constraint=text,
                                              expires_at=now + timedelta(hours=3)))
        session.commit()
        if privacy.is_no_cover(text):
            current = _cover_level(state)
            lowered = privacy.EXPOSURE_LADDER[max(0, privacy.exposure_rank(current) - 1)]
            state["privacy"] = lowered
            await update.effective_message.reply_text(
                f"No cover. Dropping it to {privacy.PRIVACY_LABELS[lowered]}.")
        else:
            await update.effective_message.reply_text("Fine. Again.")
        new, err = await _make_task(state, session)
        if not new:
            await update.effective_message.reply_text(f"Couldn't rework - {err}")
            return
        task.task_text, task.risk_level = new.task_text, new.risk_level
        task.exposure_delta, task.privacy_level = new.exposure_delta, new.privacy_level
        task.kinks_used = new.kinks_used
        task.verification_attempts, task.followup_target = 0, None
        task.expires_at = new.expires_at
        task.blocked_count += 1
        new.status = "superseded"
        session.commit()
        # The old expiry job is still pointed at the old time, so add another for the new one.
        _schedule_expiry(context, user.id, task.id)
        await update.effective_message.reply_text(
            f"REWORKED\n\n{task.task_text}\n\n{TASK_MINUTES} minutes.",
            reply_markup=task_keyboard(task.id, get_title()))
    finally:
        session.close()


async def mercy_callback(update, context):
    q = update.callback_query
    await q.answer()
    user = update.effective_user
    state = st.get_state(user.id)
    session = st.get_session()
    try:
        task = session.query(st.Task).filter_by(id=int(q.data.split("_", 1)[1]),
                                                user_id=user.id, status="pending").first()
        if not task:
            await q.edit_message_text("Nothing pending.")
            return
        # The old task stays on screen as a record; the buttons come off so it can't be pressed.
        await q.edit_message_reply_markup(reply_markup=None)
        new, err = await _make_task(state, session)
        if not new:
            await context.bot.send_message(chat_id=user.id, text=f"Couldn't write one - {err}")
            return
        task.task_text, task.risk_level = new.task_text, new.risk_level
        task.exposure_delta, task.privacy_level = new.exposure_delta, new.privacy_level
        task.kinks_used = new.kinks_used
        task.verification_attempts, task.followup_target = 0, None
        task.expires_at = new.expires_at
        new.status = "superseded"
        session.commit()
        _schedule_expiry(context, user.id, task.id)
        await context.bot.send_message(chat_id=user.id,
                                       text=f"NEW\n\n{task.task_text}\n\n{TASK_MINUTES} minutes.",
                                       reply_markup=task_keyboard(task.id, get_title()))
    finally:
        session.close()


async def giveup_callback(update, context):
    q = update.callback_query
    await q.answer()
    user = update.effective_user
    state = st.get_state(user.id)
    session = st.get_session()
    try:
        task = session.query(st.Task).filter_by(id=int(q.data.split("_", 1)[1]),
                                                user_id=user.id).first()
        if task and task.status == "pending":
            task.status = "failed"
            task.followup_target = None
            state["points"] = max(0, (state.get("points") or 0) - 5)
            state["streak"] = 0
            session.commit()
            await q.edit_message_reply_markup(reply_markup=None)
            await q.message.reply_text("Abandoned. -5.")
    finally:
        session.close()


async def retry_callback(update, context):
    q = update.callback_query
    await q.answer()
    await q.edit_message_reply_markup(reply_markup=None)
    await q.message.reply_text("Send the retry.")


async def verify_override_callback(update, context):
    """The sub says the verifier is wrong. Believe them - on a rejection or on a fail-out."""
    q = update.callback_query
    await q.answer()
    user = update.effective_user
    state = st.get_state(user.id)
    session = st.get_session()
    try:
        task = session.query(st.Task).filter_by(
            id=int(q.data.split("_", 1)[1]), user_id=user.id).first()
        if not task or task.status not in ("pending", "failed"):
            await q.edit_message_text("That one's already settled.")
            return
        gain, due = _award_completion(state, task, session, datetime.now(timezone.utc))
        context.user_data.pop("blocked_task_id", None)
        await q.edit_message_text(f"Counted. +{gain}. Streak {state['streak']}.")
        if due:
            await ask_reward(update, context, user.id)
    finally:
        session.close()


async def handle_photo(update, context):
    user = update.effective_user
    state = st.get_state(user.id)
    session = st.get_session()
    try:
        task = session.query(st.Task).filter_by(user_id=user.id, status="pending").first()
        photo = update.message.photo[-1]
        await update.message.reply_text("Checking...")
        data = bytes(await (await context.bot.get_file(photo.file_id)).download_as_bytearray())
        if len(data) < 1000:
            await update.message.reply_text("Too small.")
            return
        if not _take(state, "uploads_today", 0 if _is_admin(update) else DAILY_UPLOAD_CAP):
            await update.message.reply_text(f"Out of uploads for today ({DAILY_UPLOAD_CAP}).")
            return
        kind = "verification" if task else "user_upload"
        up = await storage.upload(data, user.id, image_type=kind)
        session.add(st.UserImage(
            user_id=user.id, telegram_file_id=photo.file_id, image_type=kind,
            cloudinary_url=up["url"] if up else None,
            cloudinary_public_id=up["public_id"] if up else None))
        session.commit()
        if not task:
            await update.message.reply_text("Saved.")
            return
        now = datetime.now(timezone.utc)
        if now > task.expires_at:
            task.status = "expired"
            session.commit()
            await update.message.reply_text("Expired. /task")
            return
        public = privacy.exposure_rank(task.privacy_level or "") >= 2
        verdict = await verify.verify_photo(data, task.task_text, task.followup_target,
                                            public=public, worn=tk.worn_line(state))
        if verdict is None:
            await update.message.reply_text(
                "Verifier's down. Resend, or tell me it looks right and I'll take your word.",
                reply_markup=verify_keyboard(task.id))
            return
        verified, missing, reason = verdict
        msglog.info("VER | uid=%s | %s | %s | %s", user.id, verified,
                    _clip(missing), _clip(reason, 200))
        await asyncio.to_thread(st.log_event, user.id, "out", "verdict",
                                f"{verified} | {missing} | {reason}", task.id)

        # verify already dropped anything the task never asked for. Second pass is a no-op
        # unless the verifier named something newly invented.
        if missing and verified != "yes":
            real = framing.relevant(missing, task.task_text, task.followup_target)
            if not real:
                verified = "yes"
            else:
                missing = ", ".join(real)

        task.verification_attempts += 1
        score = await asyncio.to_thread(render.sharpness_score, data)
        task.sharpness = int(score) if score is not None else None
        if up:
            task.cloudinary_url, task.cloudinary_public_id = up["url"], up["public_id"]

        if verified == "yes":
            task.photo_url = photo.file_id
            gain, due = _award_completion(state, task, session, now)
            await update.message.reply_text(
                f"+{gain}. Streak {state['streak']}. {state.get('points') or 0} pts.")
            if due:
                await ask_reward(update, context, user.id)
            return

        if task.verification_attempts >= 3:
            task.status = "failed"
            task.followup_target = None
            state["consecutive_failures"] = (state.get("consecutive_failures") or 0) + 1
            session.commit()
            await update.message.reply_text(
                f"Failed. {reason}", reply_markup=verify_keyboard(task.id))
            return

        left = 3 - task.verification_attempts
        keyboard = verify_keyboard(task.id)
        if missing:
            parts = framing.split_missing(missing)
            phone_miss = any(p.lower() in framing.SELFIE_INVISIBLE for p in parts)
            body_items = [p for p in parts if not framing.is_scene(p)
                          and p.lower() not in framing.SELFIE_INVISIBLE]
            scene_items = [p for p in parts if framing.is_scene(p)]
            target = body_items or scene_items
            task.followup_target = ", ".join(target) if target else None
            session.commit()
            if phone_miss and framing.needs_mirror(task.task_text):
                how = "Shoot it in the mirror - phone in frame, aimed at the glass."
            elif body_items and scene_items:
                how = (f"Close in on {', '.join(body_items)} and keep "
                       f"{', '.join(scene_items)} behind you in frame.")
            elif body_items:
                how = f"One photo of just {', '.join(body_items)} - close in, nothing else in frame."
            else:
                how = f"Reshoot with {', '.join(scene_items)} actually in the frame."
            await update.message.reply_text(
                f"Can't see {missing}. {how}\n\n{left} {'try' if left == 1 else 'tries'} left.",
                reply_markup=keyboard)
        else:
            task.followup_target = None
            session.commit()
            await update.message.reply_text(
                f"No - {reason}\n\nReshoot it so the task is obvious.\n\n"
                f"{left} {'try' if left == 1 else 'tries'} left.", reply_markup=keyboard)
    except Exception:
        logger.exception("photo failed")
        await update.message.reply_text("Error with that photo.")
    finally:
        session.close()


async def _expire_one(context, user_id, task_id):
    """Expire one task and apply the penalty. Safe to call twice - second is a no-op."""
    session = st.get_session()
    try:
        task = session.query(st.Task).filter_by(id=task_id).first()
        if not task or task.status != "pending":
            return False
        task.status = "expired"
        state = st.get_state(user_id)
        state["points"] = max(0, (state.get("points") or 0) - 10)
        state["streak"] = 0
        state["consecutive_failures"] = (state.get("consecutive_failures") or 0) + 1
        session.commit()
        try:
            await context.bot.send_message(chat_id=user_id, text="Time's up. -10.")
        except Exception:
            logger.warning(f"expiry notice failed for {user_id}")
        return True
    except Exception:
        logger.exception(f"expire failed for task {task_id}")
        return False
    finally:
        session.close()


async def expire_task(context):
    d = context.job.data
    await _expire_one(context, d["user_id"], d["task_id"])


async def avatar_cmd(update, context):
    state = st.get_state(update.effective_user.id)
    if not _take(state, "renders_today", 0 if _is_admin(update) else DAILY_RENDER_CAP):
        await update.effective_message.reply_text(
            f"Out of pictures for today ({DAILY_RENDER_CAP}). Tomorrow.")
        return
    await update.effective_message.reply_text("One sec...")
    try:
        png = await generate_render(state, scene_extra="three quarter shot")
    except Exception as exc:
        await update.effective_message.reply_text(f"Failed: {exc}")
        return
    await storage.deliver(context.bot, update.effective_chat.id, update.effective_user.id, png,
                          caption="", prefix="avatar")


async def debugavatar_cmd(update, context):
    user = update.effective_user
    await update.effective_message.reply_text("Rendering...")
    try:
        png = await generate_render(st.get_state(user.id))
    except Exception as exc:
        await update.effective_message.reply_text(f"Failed: {exc}")
        return
    await render.debug_send(context.bot, png, label="avatar", chat_id=user.id, upscale_pass=True)


async def tryn_cmd(update, context):
    user = update.effective_user
    await update.effective_message.reply_text("Batch...")
    try:
        png = await generate_render(st.get_state(user.id))
    except Exception as exc:
        await update.effective_message.reply_text(f"Failed: {exc}")
        return
    await render.debug_send(context.bot, png, label="tryn", chat_id=user.id, upscale_pass=True)


async def testreward_cmd(update, context):
    user = update.effective_user
    await update.effective_message.reply_text("Reward batch...")
    try:
        png = await generate_render(st.get_state(user.id), nude=True)
    except Exception as exc:
        await update.effective_message.reply_text(f"Failed: {exc}")
        return
    await render.debug_send(context.bot, png, label="testreward", chat_id=user.id,
                            upscale_pass=True)


async def logs_cmd(update, context):
    args = [a.lower() for a in (context.args or [])]
    everyone = "all" in args
    nums = [a for a in args if a.isdigit()]
    limit = min(int(nums[0]), 200) if nums else 40
    session = st.get_session()
    try:
        q = session.query(st.MessageLog)
        if not everyone:
            q = q.filter(st.MessageLog.user_id == update.effective_user.id)
        rows = q.order_by(st.MessageLog.id.desc()).limit(limit).all()
        rows.reverse()
        if not rows:
            await update.effective_message.reply_text("No entries.")
            return
        lines = []
        for r in rows:
            stamp = r.created_at or datetime.now(timezone.utc)
            if stamp.tzinfo:
                stamp = stamp.astimezone(timezone.utc)
            tag = f"#{r.task_id} " if r.task_id else ""
            who = f"u{r.user_id} " if everyone else ""
            lines.append(f"{stamp:%d %H:%M} {who}{r.direction.upper()} {r.kind[:4]} "
                         f"{tag}{r.body.replace(chr(10), ' \u23ce ')}")
    finally:
        session.close()
    await update.effective_message.reply_text("\n".join(lines)[-4000:])


async def reset_cmd(update, context):
    uid = update.effective_user.id
    state = st.get_state(uid)
    state["variant"] = DEFAULT_VARIANT
    state["privacy"] = None
    state["intensity"] = ui.DEFAULT_INTENSITY
    state["location"] = None
    state["location_notes"] = None
    state["venue"] = None
    state["venue_profile"] = None
    state["hide_spot"] = None
    state["context_others"] = None
    state["crowd"] = None
    state["excursion"] = None
    state["exc_skipped"] = []
    state["asked"] = {}
    state["slot_skipped"] = []
    state["pending"] = None
    st.drop_state(uid)
    await update.effective_message.reply_text("Defaults restored.")


async def scheduled_check(context):
    session = st.get_session()
    try:
        now = datetime.now(timezone.utc)
        session.query(st.LocationConstraint).filter(
            st.LocationConstraint.expires_at < now).delete(synchronize_session=False)
        session.query(st.MessageLog).filter(
            st.MessageLog.created_at < now - timedelta(days=LOG_RETENTION_DAYS)).delete(
                synchronize_session=False)
        session.commit()
        # Jobs live in memory and die with a restart, so the table is the only truth.
        overdue = session.query(st.Task.user_id, st.Task.id).filter(
            st.Task.status == "pending", st.Task.expires_at < now).all()
        stale = [(r.user_id, r.id) for r in overdue]
        due = session.query(st.UserState).filter(
            st.UserState.scheduling_enabled == True,
            st.UserState.next_task_time <= now).all()
        ids = [row.user_id for row in due]
    finally:
        session.close()

    for uid, tid in stale:
        if await _expire_one(context, uid, tid):
            logger.info(f"expired overdue task {tid} for {uid} by sweep")

    for uid in ids:
        session = st.get_session()
        state = None
        try:
            if session.query(st.Task).filter_by(user_id=uid, status="pending").first():
                continue
            state = st.get_state(uid)
            gap = slots.next_gap(state)
            if gap:
                await ask_slot(context.bot, uid, state, gap)
                state["next_task_time"] = datetime.now(timezone.utc) + timedelta(minutes=30)
                continue
            task, err = await _make_task(state, session)
            if not task:
                logger.warning(f"auto task failed for {uid}: {err}")
                state["next_task_time"] = datetime.now(timezone.utc) + timedelta(minutes=15)
                continue
            state["next_task_time"] = datetime.now(timezone.utc) + timedelta(
                minutes=random.randint(state.get("min_interval") or 30,
                                       state.get("max_interval") or 180))
            _schedule_expiry(context, uid, task.id)
            await context.bot.send_message(
                chat_id=uid, text=f"AUTO\n\n{task.task_text}\n\n{TASK_MINUTES} minutes.",
                reply_markup=task_keyboard(task.id, get_title()))
            await asyncio.sleep(1)
        except Forbidden:
            row = session.query(st.UserState).filter_by(user_id=uid).first()
            if row:
                row.scheduling_enabled = False
                session.commit()
            logger.warning(f"user {uid} blocked the bot - scheduling off")
        except Exception:
            session.rollback()
            logger.exception(f"scheduled task failed for {uid}")
        finally:
            session.close()
            if state is not None:
                st.drop_state(uid)


async def error_handler(update, context):
    logger.error("handler error", exc_info=context.error)


def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN empty")
    if ":" not in TOKEN:
        raise SystemExit(
            f"BOT_TOKEN is not a bot token - missing the ':hash' part (got {len(TOKEN)} chars)")
    if not VENICE_API_KEY:
        raise SystemExit("VENICE_API_KEY empty")

    st.init_db()
    venice.load_specs()
    storage.configure()

    app = Application.builder().token(TOKEN).read_timeout(180).write_timeout(180).build()
    if app.job_queue is None:
        raise SystemExit("job_queue unavailable - install python-telegram-bot[job-queue]")

    app.add_handler(TypeHandler(Update, log_update), group=-1)

    for name, fn in (("start", start_cmd), ("menu", start_cmd), ("help", help_cmd),
                     ("settings", settings_cmd), ("details", details_cmd),
                     ("variant", variant_cmd), ("privacy", privacy_cmd),
                     ("intensity", intensity_cmd), ("risk", intensity_cmd),
                     ("setreward", admin_only(setreward_cmd)), ("model", admin_only(model_cmd)),
                     ("payload", admin_only(payload_cmd)),
                     ("imgmodels", admin_only(imgmodels_cmd)),
                     ("textmodels", admin_only(textmodels_cmd)),
                     ("modeltest", admin_only(modeltest_cmd)),
                     ("location", location_cmd), ("clear", clear_location),
                     ("reset", reset_cmd), ("avatar", avatar_cmd), ("reward", reward_cmd),
                     ("debugavatar", admin_only(debugavatar_cmd)),
                     ("tryn", admin_only(tryn_cmd)),
                     ("testreward", admin_only(testreward_cmd)), ("skip", skip_cmd),
                     ("gender", gender_cmd), ("outfit", outfit_cmd), ("kinks", kinks_cmd),
                     ("task", task_cmd), ("status", status_cmd), ("rewards", rewards_cmd),
                     ("schedule", schedule_cmd), ("interval", interval_cmd),
                     ("logs", admin_only(logs_cmd))):
        app.add_handler(CommandHandler(name, fn))

    for pattern, fn in (
            (r"^menu_", menu_callback), (r"^wish_skip$", wish_skip_callback),
            (r"^loc_clear$", clear_location), (r"^loc_detail_skip$", location_detail_skip),
            (r"^location_", location_choice_callback),
            (r"^present_", present_callback), (r"^crowd_", crowd_callback),
            (r"^exc_yes$", exc_yes_callback), (r"^exc_no$", exc_no_callback),
            (r"^variant_", variant_callback),
            (r"^privacy_", privacy_callback), (r"^intensity_", intensity_callback),
            (r"^setreward_", setreward_callback), (r"^model_", model_callback),
            (r"^gender_", gender_callback), (r"^outfit_", outfit_callback),
            (r"^kinkmenu_", kink_menu_callback), (r"^kinkset_", kink_set_callback),
            (r"^kinks_back$", kinks_back_callback), (r"^kinks_done$", kinks_done_callback),
            (r"^complete_", complete_callback), (r"^blocked_", blocked_callback),
            (r"^giveup_", giveup_callback), (r"^retry_", retry_callback),
            (r"^vok_", verify_override_callback), (r"^mercy_", mercy_callback),
            (r"^sched_", schedule_callback)):
        app.add_handler(CallbackQueryHandler(fn, pattern=pattern))

    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, custom_input))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_error_handler(error_handler)

    app.job_queue.run_repeating(scheduled_check, interval=60, first=10,
                                job_kwargs={"misfire_grace_time": 180, "coalesce": True,
                                            "max_instances": 1})
    logger.info("harley up")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()