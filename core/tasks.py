# core/tasks.py
"""Task generation. The brief is fixed; only the model call retries.

Retries are for wrong facts - female anatomy on a male sub, a cage that is not worn,
legwear when there is none, no cover where cover is the point - not for missing style.
A task with no pet name is still a task; a task naming a pussy on a male sub is not.
Checks are HARD (rejects the attempt) or SOFT (logged, served anyway).

A kink has to be IN THE FRAME the task describes - not namechecked, not implied, but named in
the closing sentence that says what the shot must show. Each kink carries its own proof line.
Where a kink needs something - ice, a marker, a scarf - the task fetches it first, and only ONE
object is ever fetched per task. Only in public is anything gated, because only in public is
there nowhere to get it from. Some tasks carry no kink; a plain strip is a valid task, but a kink
marked YES is never dropped for a plain roll.

A physical kink is only reliable when it IS the action. Where one exists, KINK_MOVES supplies a
Move that already does it, so the proof words come from the frame rather than from a sentence the
model has to remember. Two physical kinks against one fixed Move is where both get dropped, so
they cap at one.

The band paces the strip, not the kinks. When the Move is a stance - naked or underwear only -
there is no strip to describe, so the kink limit stays open at any band. The one-object limit
only applies where the band really is a one-garment reveal.

Home with nobody in is the loosest setting there is. Nothing can walk in, so the body runs two
bands ahead, the kink floor is ignored, plain tasks are rarer, and the band stops rationing.
Everywhere else the band still has to reach what a kink needs.

A move cancels that offset. The two bands ahead are for the room they are alone in - once the
task sends them out of it, they are somewhere a stranger could walk past, so the body falls back
to the band and the risk number rises by however many rungs the move cost. Risk obeyed, not
inflated.

Exhibitionism is a claim about being seen, so it drives the Move. If it is selected and the Move
does not already put them at glass or a door, the Move is replaced with one that does - a window,
the open front door, the landing - and the rung rises by the step that costs. Alone at home this
is the only thing that raises exposure, because the body offset is already as far as it goes.
A room with nobody in it is not exposure.

Public trades the act down for the number. Out there the band is capped at 3, or 4 when the crowd
is only two or three people, so a 5 on the readout is still something they can get away with. Quick
is forced regardless of rung, props are gone, and sustained action is banned outright - a held pose
is a held pose with someone walking past it. The quiet spot is not optional; without it the task is
not safe, it is just hopeful. The code supplies it when the model forgets, so it is never a
rejection. Only the readout scales with public, never the act.

Naked splits two ways. Naked with nothing on has no garment to name. Naked apart from one thing
has exactly that one thing - and the checks judge against what is actually worn, not a blanket ban.
Naked also drops the exposure kink, because the body is already the exposure.

Quick tasks use short single-action moves and may name one fitting, not build around one. They
carry no props, except one worn item when a selected kink needs something on the body.
Sustained action (edging, holding a pose) is only allowed once cover is named.

Intensity sets a ceiling, not a slot. The roll is weighted to the top but never exceeds it. Brutal
is a permission, not a promise: it mostly hands back 5s, sometimes a 4, and a set share of the
time a breather two bands down. Public never changes the band - it scales the number the sub is
shown, because the same act is a bigger deal in an aisle. Alone, the band holds but the body runs
ahead: nothing can walk in, so a 1 can still take their clothes off.

Public also carries a crowd count. Three people spread across a shop floor leave room for a held
pose; a Saturday crowd takes a band off and brings the cover requirement down a step, because
the danger is being walked in on, not being seen.

At home with nobody in, another room is not exposure. Only the window or the door out of it
raises the rung - one step for the glass, two for leaving.

Attire drives the Move. Naked means a stance and no garment named. Underwear alone means the
waistband and nothing else. Nothing under the legwear means the legwear, not boxers. The wardrobe
is listed back to the model verbatim and naming anything outside it is a hard failure.

Excursions are the profile's moves. A move that leaves the room is offered before the task is
written, so the sub can say whether it is reachable. Going out of the room means covering up
first, and the cover is stated and then shed at the spot - never carried in silence. The
destination is the setting: it is named, and the action happens there. That holds for every
move, not only the ones the sub was asked about.

Column keys are prefixed (kink_exposure). Table keys are bare (exposure). Never mix them.
"""

import os, re, random, logging
from datetime import datetime, timezone

from . import contract, privacy, text, venue, venue_ai, venice
from .state import LocationConstraint, _PERSIST
from .tables import kinks

logger = logging.getLogger(__name__)

PROP_CHANCE = float(os.getenv("PROP_CHANCE", "0.10"))
EXPOSURE_CHANCE = float(os.getenv("EXPOSURE_CHANCE", "0.35"))
EXCURSION_CHANCE = float(os.getenv("EXCURSION_CHANCE", "0.35"))
PLAIN_CHANCE = float(os.getenv("PLAIN_CHANCE", "0.12"))
QUICK_AT = 2
NOT_QUICK_BONUS = 1
COVER_AT_RISK = 4
FALLBACK_OUTFIT = "clothing"
MAX_ATTEMPTS = 3
RECENT_KINKS = 12
SOFT_INTENSITY = ("soft", "gentle")
MAX_KINKS = 2
# Alone, plain tasks are half as likely - there is nobody to perform for, so the kink is the point.
ALONE_PLAIN_SCALE = 0.5
# At and above this body band, no object is fetched while the kink limit is one.
NO_FETCH_BAND = 5

# How many times a sub may turn down an excursion before the task stays put.
MAX_EXCURSION_TRIES = 2

# The ceiling each intensity allows. The roll below never exceeds it.
INTENSITY_CEILING = {"soft": 1, "gentle": 2, "standard": 3, "harsh": 4, "brutal": 5}
DEFAULT_CEILING = 3
# Steepness of the falloff toward the ceiling. 0.0 is flat across the whole range; higher
# clusters at the top. 1.0 is a cliff - a band 1 under brutal is barely 9%.
BAND_FALLOFF = float(os.getenv("BAND_FALLOFF", "0.6"))
# A breather regardless of ceiling. Brutal is a permission, not a promise.
BREATHER_CHANCE = float(os.getenv("BREATHER_CHANCE", "0.15"))
# Public multiplies the readout, never the act. A 3 in an aisle reads as a 5.
PUBLIC_SCALE = 2
# Alone, the risk is not exposure - nothing can walk in. The body runs two bands ahead.
# A move cancels this: once they are out of the room, the band is the band again.
ALONE_BODY_OFFSET = 2

# Only asked in public, and only public tasks read it. A crowd is the one thing that can make
# a public task impossible, so it moves the ceiling and the point at which cover is required.
CROWD_OPTIONS = {"few": "A Few", "some": "Scattered", "many": "Busy"}
CROWD_DESC = {
    "few": "two or three people, well spread out",
    "some": "a scattering of people, some of them within sight",
    "many": "people everywhere, none of them looking at you",
}
CROWD_SHIFT = {"few": 1, "some": 0, "many": -1}
# At this crowd, cover stops being optional two bands earlier.
COVER_AT_CROWD = 3

# Out there the act stays modest and the number does the talking. A 5 on the readout is still
# something they can get away with, because the readout already carries PUBLIC_SCALE.
PUBLIC_BAND_CAP = 3
PUBLIC_BAND_CAP_FEW = 4
# Sustained action is the thing that gets you caught out there. These are matched with word
# boundaries: a bare substring test lets "edge" hit "ledge" and "hedge", and "until" fires on
# "until it's out", which is a single action.
PUBLIC_LONG_PATTERNS = (
    r"\bwork yourself\b", r"\bkeep going\b", r"\bkeep at it\b", r"\bhold it there\b",
    r"\bfor a slow count\b", r"\buntil you(?:'re| are) at the edge\b",
    r"\buntil it(?:'s| is) at the edge\b", r"\bstop(?:ping)? just short\b",
    r"\bfor (?:a|the) (?:count|minute)\b",
)

# A physical kink needs the body band that exposes its target. Verbal ones are cheap, not free.
# Alone at home this floor is skipped - the body is already two bands ahead and nothing is coming.
KINK_MIN_BAND = {
    "kink_spanking": 2, "kink_cbt": 2, "kink_nipple": 2, "kink_gags": 2,
    "kink_bondage": 2, "kink_marking": 2, "kink_temperature": 2, "kink_sensory": 2,
    "kink_breathplay": 2, "kink_feminization": 2, "kink_service": 2,
    "kink_anal": 3, "kink_petplay": 3,
}

KINK_PROOF = {
    "spanking": ("red", "smacked", "hand raised", "hand on the arse", "struck"),
    "cbt": ("squeez", "pull", "hand on the balls", "balls in one hand"),
    "nipple": ("pinch", "nipple"),
    "temperature": ("ice", "cold", "frozen", "ice cube"),
    "marking": ("written", "write", "marker", "scrawled", "the word"),
    "gags": ("gag", "in the mouth", "mouth", "muffled", "filled"),
    "bondage": ("tied", "tie", "bound", "rope", "cuffed", "wrist", "behind your back"),
    "sensory": ("blindfold", "eyes shut", "eyes closed"),
    "breathplay": ("breath", "held", "holding it", "the count", "counting"),
    "edging": ("edge", "stopped", "just short", "hand on"),
    "anal": ("plug", "base", "seated"),
    "petplay": ("all fours", "hands and knees", "face low", "crawl", "kneeling"),
    "feminization": ("knicker", "panties", "skirt", "bra", "heels", "dress", "blouse",
                     "stocking"),
    "service": ("held", "holding", "hold", "in your hand", "brought", "fetched", "held up",
                "beside"),
    "exposure": ("bare", "naked", "skin", "exposed", "on show", "waistband", "out over"),
    "exhibitionism": ("window", "glass", "door", "outside", "street", "balcony", "landing",
                      "pavement", "porch", "step out"),
    "humiliation": ("ridiculous", "silly", "whole of you", "full length", "good little",
                    "toy"),
    "degradation": ("floor", "kneel", "face down", "low", "ground", "little"),
    "social_media": ("post", "posted", "caption", "grid"),
    "roleplay": ("dressed as", "playing", "in character", "as a"),
    "watersports": ("wet", "piss", "toilet", "bath", "damp"),
    "pain": ("red", "sting", "marked", "ache"),
}

KINK_KIT = {
    "temperature": "a glass of cold water, ice, or a can from the fridge",
    "marking": "a pen or a marker",
    "gags": "a scarf, a tie, or a sock",
    "bondage": "a belt, a dressing gown cord, or a scarf",
    "sensory": "a scarf or a sleep mask",
    "anal": "a plug",
    "feminization": "knickers, a skirt, or a bra from the drawer",
    "service": "something of hers to fetch and hold - a shoe, a glass, a brush",
    "roleplay": "one item that says the role - a collar, an apron, a heel",
}

KINK_KIT_WORDS = {
    "temperature": ("ice", "cold", "frozen", "can", "glass"),
    "marking": ("marker", "pen"),
    "gags": ("scarf", "tie", "sock"),
    "bondage": ("belt", "rope", "cord", "scarf", "cuff"),
    "sensory": ("scarf", "mask", "blindfold"),
    "anal": ("plug",),
    "feminization": ("dress", "skirt", "blouse", "bra", "heels", "stocking", "tights",
                     "lingerie", "thong", "panties", "knickers", "corset", "chemise"),
    "service": ("shoe", "glass", "brush", "cup", "book", "belt", "heel"),
    "roleplay": ("collar", "apron", "heel"),
}

PUBLIC_KIT_KINDS = {"temperature", "marking", "gags", "bondage", "sensory", "roleplay",
                    "service"}

KINKS = [k for k in kinks.KINK_CATEGORIES if k in _PERSIST]


def _check_kinks():
    missing = sorted(set(kinks.KINK_CATEGORIES) - set(KINKS))
    for name in missing:
        logger.warning(f"kink '{name}' has no column - never selectable")
    return missing


MISSING_KINKS = _check_kinks()

RISK_LEVELS = {1: "Comfortable", 2: "Mild", 3: "Committed", 4: "Bold", 5: "Brazen"}

SKIN_BY_RISK = {
    1: "the item over the subject shifted aside, nothing off",
    2: "the item over the subject opened, one quick moment",
    3: "the item over the subject opened properly and pulled clear - hem up, or waistband down past the hip",
    4: "as above, and taken far enough that there is nothing in the way of the shot",
    5: "that item off entirely, or stripped right down - only if the cover allows it, and held there",
}

PUBLIC_SKIN = {
    1: "and nothing comes off - the item shifted aside, nothing more",
    2: "and nothing comes off - the item opened, one quick moment",
    3: "and nothing comes off - the {X} out over the waistband, one hand over it",
    4: "and nothing comes off - the waistband to mid-thigh, the {X} out, hand close",
    5: "and nothing comes off - the waistband to mid-thigh, turned side on so the {X} and a "
       "cheek of the arse both read, one hand on the fabric, done",
}

COVER_BEATS = {
    "alone": "no cover needed - take your time",
    "caught": "keep it low and finish before anyone comes",
    "about": "people are around and not looking - get behind {spot}",
    "watched": "people are looking - get out of the eyeline, behind {spot}",
}

QUICK_COVER = {
    "about": "get out of the flow - {spot}",
    "watched": "put your back to the flow with {spot} behind you. Unnoticed beats seen and accepted",
}

COVER_WORDS = ("behind", "back to", "back against", "out of the", "eyeline", "alcove",
               "partition", "pillar", "column", "shelving", "shelf", "corner", "round the",
               "away from", "side of", "facing the")

RELOCATE_WORDS = ("quiet", "empty", "out of the way", "out of sight", "out of the flow",
                  "back to the wall", "against the wall", "corner", "aisle", "stairwell",
                  "stairs", "fitting room", "back of", "away from", "tucked", "shoulder to",
                  "off to the side", "dead end", "side street", "end of the")

GENERIC_FITTINGS = {"seating", "car park", "concourse", "window", "door", "floor",
                    "corner", "bench", "chair", "table", "counter", "mirror", "wall",
                    "arcade", "entrance"}

PROP_WORDS = ("propped", "prop your", "prop it", "balance it", "balances it",
              "set the phone", "stand it up", "leans against", "against the wall")

# Garment families. A family fails only if no member of it is actually worn - naming trousers
# over jeans is fine, naming a skirt over jeans is not. "top" is left out of the upper family
# because "top of the arse" and "top band" trip it constantly.
GARMENT_GROUPS = (
    ("jeans", "denim", "trousers", "pants", "chinos", "joggers", "sweatpants", "cargo",
     "slacks"),
    ("shorts",), ("skirt",), ("dress",),
    ("boxers", "briefs", "panties", "knickers", "thong", "jock", "underwear", "g-string"),
    ("shirt", "tee", "blouse", "jumper", "hoodie", "pullover", "sweater", "vest", "crop"),
    ("bra",), ("leggings", "tights", "stockings"),
)

GENDER_GUIDELINES = {
    "male": (["flat chest", "abs", "cock", "balls", "ass"],
             "male - say chest, never breasts, and never cunt or pussy"),
    "female": (["cleavage", "breasts", "nipples", "pussy", "ass"], "female - no cock"),
    "trans": (["chest", "breasts", "cock", "pussy", "ass"], "breasts and cock both present"),
    "nonbinary": (["chest", "breasts", "genitals", "ass"], ""),
}

PET_NAMES = ("puddin", "doll", "sweetheart", "babe", "darling", "pet", "baby")

KINK_BEAT = {
    "temperature": "ice held against the skin, or a cold surface pressed to it",
    "marking": "something written on the skin with a marker, still legible",
    "cbt": "balls squeezed or pulled, and held",
    "anal": "a plug seated, the base showing",
    "gags": "something in the mouth, muffled",
    "nipple": "a nipple pinched and held",
    "spanking": "a hand brought down hard on the arse",
    "bondage": "wrists held behind the back or tied",
    "sensory": "eyes shut, or a blindfold on",
    "breathplay": "breath held to a slow count and released - say the count",
    "edging": "worked to the edge and stopped",
    "petplay": "on all fours, face low",
    "feminization": "something feminine actually worn",
    "service": "something fetched and held up beside the body, clearly in shot",
}

KINK_VERBAL = {
    "exposure": "a line about being seen",
    "exhibitionism": "a line about who could walk in",
    "humiliation": "a line making him sound ridiculous",
    "degradation": "a word for what he is",
    "social_media": "a line about where this would go",
    "roleplay": "a role played straight, one line of it",
    "watersports": "a line about needing to piss",
    "pain": "a line about the sting",
}

FEMININE_WORDS = ("dress", "skirt", "blouse", "bra", "heels", "stocking", "tights",
                  "corset", "chemise", "nightie", "lingerie", "thong", "panties",
                  "makeup", "hair clip")

FALLBACKS = {
    1: "Hook a thumb in the waistband and ease it down an inch, puddin' - {beat}. Photo wants the band and how far it's gone.",
    2: "Ease that waistband down and hold it, doll - {beat}. Photo wants {X} and how far it's gone.",
    3: "Get it out and hold it clear, sweetheart - {beat}. Photo wants {X} and the skin either side.",
    4: "Get {cover}, babe, ease the waistband to mid-thigh and bring {X} out - {beat}. Photo wants {X} and the bare arse behind it.",
    5: "{cover}, doll, strip right down and get it all out - {beat}. Photo wants {X}, all of it, and nothing hiding it.",
}

NUDE_FALLBACKS = {
    1: "Stand square where you are, puddin' - {beat}. Photo wants the whole of you, head to knees.",
    2: "Turn side on and let the shape read, doll - {beat}. Photo wants your flank and your hip.",
    3: "Hands behind your head and chest out, sweetheart - {beat}. Photo wants the chest and the belly under it.",
    4: "Get {cover}, babe, one knee up and hips open - {beat}. Photo wants the inside of the thigh and {X}.",
    5: "{cover}, doll, feet apart and back to the lens - {beat}. Photo wants {X} from behind, legs open, nothing hidden.",
}

DEFAULT_BEAT = {
    1: "and say what you want done to you",
    2: "and tell me the one thing you'd beg for",
    3: "and say what you'd let someone do to it",
    4: "and name the thing you'd let them do without asking",
    5: "and a line about what you'd do if someone walked in",
}

BODY_LABELS = ("TASK:", "SETTING:", "EXPOSURE:", "PEOPLE:", "CONTEXT:", "COVER:",
               "RISK:", "PRIVACY:", "LOCATION:", "SKIN:", "MOVE:", "KINK:", "BACKDROP:",
               "ONLY:", "NOTE:", "STEP:", "RULES:")

LEGWEAR_WORDS = ("trouser", "jean", "shorts", "jogger", "sweatpant", "legging",
                 "skirt", "kilt", "cargo", "chino", "tights")
LEGWEAR_TELLS = ("trouser", "fly", "zip", "pocket")
OUT_WORDS = ("lobby", "out into", "out onto", "outside", "car park", "pavement",
             "steps", "street", "concourse", "foyer", "reception", "stairwell",
             "corridor", "hallway", "landing", "balcony", "doorway")

HOME_EXPOSURE = ("window", "glass", "curtain", "blind", "balcony", "garden", "yard",
                 "outside", "front door", "doorstep", "porch", "street", "drive",
                 "path", "gate", "landing", "shared hall")

LEAVE_WORDS = ("outside", "front door", "doorstep", "porch", "street", "drive",
               "path", "gate", "garden", "yard", "balcony", "landing", "shared hall")

EXPOSURE_WORDS = ("window", "glass", "door", "doorway", "outside", "out onto", "out into",
                  "street", "balcony", "landing", "pavement", "porch", "step out")

NON_ENGLISH = ("continuar", "continuer", "verdader", "falso", "eikä", "sittemmin",
               "jätti", "perillisi", "apartmentuak", "och", "att", "med", "för",
               "är", "nous", "vous", "avec", "pour", "dans", "pero", "porque",
               "este", "esta", "muy", "mucho")
ANATOMY_WORDS = ("cock", "balls", "arse", "ass", "chest", "breast", "nipple",
                 "pussy", "genitals", "thigh", "hip", "bare", "naked", "nude",
                 "strip", "cage")
SUSTAINED_WORDS = ("until", "keep going", "work yourself", "hold it there", "edge")

MINIMAL_WORDS = ("nude", "naked", "nothing but", "underwear", "boxers", "briefs",
                 "panties", "thong", "bra", "shorts", "skirt", "kilt")
NUDE_WORDS = ("nude", "naked", "nothing but")

GARMENT_WORDS = ("waistband", "fly", "zip", "hem", "shirt", "trousers", "pants",
                 "boxers", "briefs", "jeans", "knickers", "panties", "bra", "top",
                 "skirt", "shorts")

UNDERWEAR_WORDS = ("boxers", "boxer", "briefs", "thong", "jock", "panties", "knickers",
                   "underwear", "g-string", "pouch")
UPPER_WORDS = ("shirt", "top", "tee", "jumper", "pullover", "hoodie", "bra", "blouse",
               "sweater", "vest", "crop")
NO_UNDER_WORDS = ("no underwear", "no boxers", "no knickers", "no panties", "no briefs",
                  "nothing under", "commando")

GARMENT_NOUNS = ("jeans", "trousers", "pants", "shorts", "skirt", "dress", "leggings",
                 "joggers", "chinos", "denim", "shirt", "pullover", "jumper", "hoodie",
                 "underwear", "boxers", "briefs", "thong", "jock", "panties", "knickers",
                 "bra")

GARMENT_MOVE_WORDS = ("waistband", "band", "fly", "zip", "hem", "elastic", "pouch",
                      "strap") + GARMENT_NOUNS

# Words in a move that say where, not how. The rest are the destination and must appear.
EXCURSION_STOP = {"standing", "stand", "sitting", "sit", "kneeling", "kneel", "leaning",
                  "lean", "walking", "walk", "going", "step", "steps", "near", "beside",
                  "against", "with", "your", "then", "into", "out", "over", "there", "here",
                  "just", "somewhere"}

GEAR_PHYSICS = {
    "cage": "worn on the cock and invisible until whatever is over it moves. Over trousers: fly open, waistband to mid-thigh, underwear with it. Over a thong or nothing: the waistband down or aside is the whole job. A shirt off reveals nothing. It can be lifted off, but then it is an object in your hand and no longer worn - say which.",
    "chastity": "same as a cage - whatever is over it moves, waistband to mid-thigh at most. Shirt is irrelevant to the shot.",
    "plug": "a plug is inside - it is invisible from the front. It needs either a rear view with the phone held low behind you, or your back turned to a mirror. It cannot share a frame with something held out in front.",
    "blindfold": "a blindfolded sub cannot see the phone - give a timer, a count, or a mirror",
    "rope": "roped arms cannot hold the phone",
    "cuffs": "cuffed wrists mean the phone is propped or on a timer",
    "collar": "a collar means a leash is available",
    "heels": "heels change the stance and the balance",
}

MOVES = {
    1: ["hook a thumb in the waistband and ease it down an inch",
        "lift the hem to the navel and hold it there",
        "drag a fingertip down your own sternum and leave it low"],
    2: ["lift the hem to just under the nipple and hold it",
        "ease the waistband down to the top of the arse and hold it",
        "cup yourself through the fabric and squeeze once"],
    3: ["pull the hem up over one nipple and leave it there",
        "ease the waistband down and bring the {X} out over it",
        "get a hand inside and work yourself slowly"],
    4: ["ease the waistband down to mid-thigh and bring the {X} and balls out",
        "turn your back, ease the waistband to mid-thigh, and let the arse read",
        "get the {X} out and work it, stopping just short"],
    5: ["ease the waistband to mid-thigh, bring the {X} out and turn side on so the {X} and a cheek of the arse both read",
        "lift the hem over a nipple, ease the waistband to mid-thigh, and hold both",
        "everything out, working yourself with the other hand, held at the edge"],
}

NUDE_MOVES = {
    1: ["stand square and drop your shoulders",
        "sit back and let your hands rest on your thighs"],
    2: ["turn side on and let the shape read",
        "one hand flat on the belly, weight on one hip"],
    3: ["hands behind your head, chest out, feet apart",
        "stand facing the lens with your legs apart and your arms loose"],
    4: ["one knee up on the frame, hips open",
        "turn your back, feet apart, and look over your shoulder"],
    5: ["back to the lens, feet wide, bent forward and holding it",
        "on the bed with your legs open and your hips lifted"],
}

WAISTBAND_MOVES = {
    1: ["hook a thumb in the waistband and ease it down an inch",
        "run a thumb along the waistband and leave it there"],
    2: ["ease the waistband down to the top of the arse and hold it",
        "pull the front of the waistband out and let it snap back"],
    3: ["ease the waistband down and bring the {X} out over it",
        "get a hand inside the waistband and work yourself slowly"],
    4: ["ease the waistband to mid-thigh and bring the {X} out",
        "turn your back, ease the waistband to mid-thigh, and let the arse read"],
    5: ["ease the waistband to mid-thigh, bring the {X} out and turn side on so the {X} and a cheek of the arse both read",
        "get the {X} out over the band and hold it there"],
}

QUICK_MOVES = {
    1: ["hook a thumb in the waistband and ease it down an inch",
        "lift the hem to the navel and hold it there"],
    2: ["lift the hem to just under the nipple and hold it",
        "ease the waistband down to the top of the arse and hold it",
        "cup yourself through the fabric and squeeze once"],
    3: ["pull the hem up over one nipple and leave it there",
        "ease the waistband down and bring the {X} out over it",
        "get a hand inside and work yourself slowly"],
    4: ["ease the waistband to mid-thigh and get the {X} out",
        "turn your back, ease the waistband to mid-thigh, and let the arse read"],
    5: ["ease the waistband to mid-thigh, bring the {X} out and hold it there",
        "everything out over the band, held"],
}

HOME_MOVES = {
    3: ["sit back on the sofa, get the {X} out and work it slowly",
        "stand at the counter with the hem up and your back to the mirror"],
    4: ["kneel up on the bed, waistband to mid-thigh, and lean forward so the arse reads",
        "get the {X} out and work it against the door frame, stopping short"],
    5: ["on your back on the bed, legs open, everything out and held at the edge",
        "face down over the arm of the sofa, waistband to the knees, and hold the pose"],
}

PUBLIC_MOVES = {
    4: ["ease the waistband down and bring the {X} out over it",
        "get the {X} out and hold it clear of the fabric"],
    5: ["ease the waistband to mid-thigh, bring the {X} out and turn side on so the {X} and a "
        "cheek of the arse both read",
        "ease the waistband to mid-thigh, get the {X} out and hold it there for a slow count"],
}

KINK_MOVES = {
    "exhibitionism": {
        "window": ["open the curtains right back and stand square in the window",
                   "stand at the glass, side on, and leave the curtain open",
                   "kneel up on the sill or on a chair at the window, facing out"],
        "outside": ["open the front door and stand in the doorway",
                    "step out onto the doorstep and leave the door open behind you",
                    "stand on the landing outside the door where the stairwell can see"],
    },
    "spanking": ["turn your back, waistband to mid-thigh, and push your arse out at the lens"],
    "cbt": ["get the balls out over the waistband and hold them up in one hand"],
    "nipple": ["pull the hem up over one nipple and pinch it, holding it clear"],
    "anal": ["turn your back, waistband to mid-thigh, and get the plug's base showing"],
}

VOICE = """SHE IS TALKING TO HIM. This is not a brief and not a set of instructions - it is Harley
giving an order and enjoying it.

- Second person, present tense, imperative. "Get it out." Not "you should get it out."
- One pet name, two at most: puddin', doll, sweetheart, babe, darling. Never three.
- One aside, in brackets or after a dash - something she finds funny. Never two.
- Contractions everywhere. No "in order to", "ensure", "proceed", "utilise".
- Short sentences. Three clauses is one clause too many.
- The verbs carry it. She is delighted. Let her be."""


def worn_line(state):
    """Canonical outfit line. 'clothing' only when nothing is known."""
    return (state.get("outfit_detail")
            or ", ".join(state.get("outfit_items") or [])
            or state.get("current_outfit")
            or FALLBACK_OUTFIT)


def has_outfit(state):
    """Predicate for slots._filled - do not compare worn_line strings."""
    return worn_line(state) != FALLBACK_OUTFIT


def degraded_note(state):
    """Named failures, or a flat admission when only soft misses were left."""
    why = ", ".join(state.get("task_failed") or [])
    if why:
        return f"\n\n(Safe one - {why}. Ask for another if you want it fresh.)"
    return "\n\n(Safe one - the writer missed three times. Ask for another if you want it fresh.)"


def _bare(kink):
    return kink.replace("kink_", "", 1)


def _garment_list(outfit):
    """The wardrobe, split so the model cannot read it as one long name."""
    parts = re.split(r",| with | and ", outfit or "")
    return ", ".join(p.strip() for p in parts if p.strip()) or outfit


def _gear_notes(outfit):
    low = (outfit or "").lower()
    hits = []
    for k, v in GEAR_PHYSICS.items():
        if k not in low:
            continue
        if re.search(rf"\b(no|without|not wearing|off)\s+(the\s+|a\s+|my\s+)?{k}\b", low):
            continue
        hits.append(v)
    return " / ".join(hits[:3])


def _has_legwear(outfit):
    return any(w in (outfit or "").lower() for w in LEGWEAR_WORDS)


def _relocates(move):
    return bool(move) and any(w in move.lower() for w in OUT_WORDS)


def _move_text(item):
    if isinstance(item, (list, tuple)) and item:
        return str(item[0])
    return str(item)


def _names_mirror(move):
    return bool(move) and any(w in move.lower() for w in ("mirror", "glass", "reflection"))


def _sustained(low):
    return any(re.search(p, low) for p in PUBLIC_LONG_PATTERNS)


def _nude(outfit):
    return any(w in (outfit or "").lower() for w in NUDE_WORDS)


def _no_underwear(outfit):
    return any(w in (outfit or "").lower() for w in NO_UNDER_WORDS)


def _underwear_only(outfit):
    low = (outfit or "").lower()
    if _no_underwear(outfit) or not any(w in low for w in UNDERWEAR_WORDS):
        return False
    return not _has_legwear(outfit) and not any(w in low for w in UPPER_WORDS)


def _feminine(outfit):
    return any(w in (outfit or "").lower() for w in FEMININE_WORDS)


def _nude_kit(outfit):
    if not _nude(outfit):
        return ()
    low = (outfit or "").lower()
    return tuple(w for w in GARMENT_NOUNS + ("waistband",) if w in low)


def _has_kit(bare, low):
    return any(w in low for w in KINK_KIT_WORDS.get(bare, ()))


def _needs_fetch(bare, low):
    return bare in KINK_KIT and not _has_kit(bare, low)


def _kink_allowed(kink, *, outfit, public):
    bare = _bare(kink)
    nude = _nude(outfit)
    if bare == "exposure":
        return not nude
    if bare == "feminization":
        return _feminine(outfit)
    if bare == "roleplay":
        if nude:
            return bool(_gear_notes(outfit))
        return bool(_feminine(outfit) or _has_legwear(outfit) or _gear_notes(outfit))
    if not public:
        return True
    if bare == "anal":
        return "plug" in (outfit or "").lower()
    return bare not in PUBLIC_KIT_KINDS


def _one_fetch(selected, outfit):
    low = (outfit or "").lower()
    kept, used = [], False
    for kink in selected:
        needs = _needs_fetch(_bare(kink), low)
        if needs and used:
            continue
        used = used or needs
        kept.append(kink)
    return kept


def _wrong_garment(low, outfit):
    """Garment families the task names that they are not wearing."""
    worn = (outfit or "").lower()
    bad = []
    for group in GARMENT_GROUPS:
        if not any(re.search(rf"\b{w}", low) for w in group):
            continue
        if not any(re.search(rf"\b{w}", worn) for w in group):
            bad.append(group[0])
    return bad


def _photo_clause(text):
    low = (text or "").lower()
    i = low.rfind("photo")
    if i >= 0:
        return low[i:]
    parts = re.split(r"(?<=[.!?])\s+", low.strip())
    return parts[-1] if parts else ""


def _spot_phrase(spot):
    s = (spot or "").strip()
    if not s:
        return "somewhere out of the way"
    if s.split(" ", 1)[0].lower() in ("in", "behind", "under", "by", "at", "beside", "next"):
        return s
    return f"behind {s}"


def _distinct_fittings(low, fittings):
    return {f for f in fittings
            if len(f) > 4 and f.lower() not in GENERIC_FITTINGS and f.lower() in low}


def _excursion_words(move):
    """The destination words in a move. Empty means the move says nothing specific."""
    return [w for w in re.findall(r"[a-z']+", (move or "").lower())
            if len(w) > 3 and w not in EXCURSION_STOP]


def subject_noun(state, outfit):
    low = (outfit or "").lower()
    if "cage" in low or "chastity" in low:
        return "cage"
    # The variant wins over the gender label - a female sub can be packing.
    if (state.get("variant") or "") == "penis":
        return "cock"
    return {"male": "cock", "trans": "cock", "female": "pussy"}.get(state.get("gender"), "it")


def _noun(subject):
    return "it" if subject == "it" else f"the {subject}"


def _roll_band(ceiling):
    ceiling = max(1, min(5, ceiling))
    if ceiling == 1:
        return 1
    # A breather now and then whatever the ceiling. Brutal is a permission, not a promise.
    if random.random() < BREATHER_CHANCE:
        return random.randint(1, max(1, ceiling - 2))
    levels = list(range(1, ceiling + 1))
    weights = [1.0 / (ceiling - level + 1) ** BAND_FALLOFF for level in levels]
    return random.choices(levels, weights=weights, k=1)[0]


def _pick_move(band, state, subject, quick=False, public=False, alone=False,
               nude=False, under_only=False):
    if nude:
        pool_src = NUDE_MOVES[band]
    elif under_only:
        pool_src = WAISTBAND_MOVES[band]
    elif quick and public and band >= 4:
        pool_src = PUBLIC_MOVES[min(band, 5)]
    elif quick:
        pool_src = QUICK_MOVES[band]
    elif alone and band >= 3:
        pool_src = HOME_MOVES[band]
    else:
        pool_src = MOVES[band]
    pool_all = [m.format(X=subject) for m in pool_src]
    recent = state.get("recent_moves") or []
    pool = [m for m in pool_all if m not in recent]
    return random.choice(pool or pool_all)


def _exposure_move(prof):
    """A move that actually gets them seen. Outside if the place has an exit, else the glass."""
    can_leave = any(any(w in _move_text(m).lower() for w in LEAVE_WORDS)
                    for m in (prof.get("moves") or []))
    return random.choice(KINK_MOVES["exhibitionism"]["outside" if can_leave else "window"])


def _select_kinks(yes, okay, recent=(), limit=MAX_KINKS):
    recent = set(recent)
    yes = [k for k in yes if k not in recent] or list(yes)
    okay = [k for k in okay if k not in recent] or list(okay)
    selected = []
    if yes:
        selected.append(random.choice(yes))
    for _ in range(limit - len(selected)):
        avail = [k for k in okay if k not in selected]
        if not avail:
            break
        selected.append(random.choice(avail))
    return selected


def _beat_for(kink, band):
    if kink:
        beat = KINK_BEAT.get(_bare(kink)) or KINK_VERBAL.get(_bare(kink))
        if beat:
            return beat
    return DEFAULT_BEAT[band]


def _fallback(band, subject, kink, spot, public=False, location="", nude=False):
    if public:
        spot = "somewhere quiet"
    template = NUDE_FALLBACKS[band] if nude else FALLBACKS[band]
    beat = _beat_for(kink, band)
    # A verbal kink's line is a description of the line, not the line - spliced straight in it
    # reads like a note to the writer. Fall back to the plain beat instead.
    if kink and _bare(kink) in KINK_VERBAL and _bare(kink) not in KINK_BEAT:
        beat = DEFAULT_BEAT[band]
    text = template.format(X=_noun(subject), beat=beat, cover=_spot_phrase(spot))
    if public:
        return f"Get somewhere quiet first, then: {text[0].lower()}{text[1:]}"
    place = (location or "").split(" - ")[0].strip()
    if place:
        return f"{place}. {text[0].upper()}{text[1:]}"
    return text[0].upper() + text[1:]


def _tidy(text):
    kept = [l for l in text.splitlines()
            if not any(l.strip().upper().startswith(p) for p in BODY_LABELS)]
    text = "\n".join(kept)
    text = text.replace("**", "").replace("__", "")
    text = re.sub(r"[\u2705\u274c\u2714\u2716\u2b50\ufe0f]+", "", text)
    text = text.replace(" \u2014 ", " - ")
    text = re.sub(r"(?<![\w*])\*(?!\s)([^*\n]+)\*", r"\1", text)
    text = re.sub(r"_+", "", text)
    text = re.sub(r"[ \t]*\([ \t]*\)", "", text)
    text = re.sub(r"[ \t]*\)[ \t]*(?=[;,.] )", "", text)
    text = re.sub(r"[ \t]+([;,.] )", r"\1", text)
    text = re.sub(r";[ \t]*$", ".", text)
    text = re.sub(r"\.(?=[A-Za-z])", ". ", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def _parse(response):
    blocks, current, setting = [], [], None
    for line in (response or "").splitlines():
        s = line.strip()
        if not s:
            continue
        m = re.match(r"^[*_#\s]*TASK[*_]*\s*:\s*(.+)", s, re.IGNORECASE)
        if m:
            if current:
                blocks.append(" ".join(current))
            current = [m.group(1).strip()]
            continue
        m = re.match(r"^[*_#\s]*SETTING[*_]*\s*:\s*(.+)", s, re.IGNORECASE)
        if m:
            setting = m.group(1).strip()
            continue
        if re.match(r"^[*_#\s]*(EXPOSURE|PEOPLE|CONTEXT|COVER|RISK|PRIVACY|LOCATION|KINK)"
                    r"[*_]*\s*:", s, re.IGNORECASE):
            continue
        current.append(s)
    if current:
        blocks.append(" ".join(current))
    return (_tidy(max(blocks, key=lambda b: len(b.split())) if blocks else ""), setting)


SHARED = """- ONE task only. One TASK line, one SETTING line, one EXPOSURE line. Never a second draft.
- Two steps maximum. A conditional counts as two on its own.
- One action, one photo, photo proof required.
- No time durations.
- Never use: {forbidden}
- The Move line is fixed content. Adapt it to what is worn and what the gear allows; never replace it. It already names the body part correctly - keep that noun.
- The Move is ONE action plus ONE stance. Do not add a second garment, a second location, or a second stance on top of it.
- Never name a body part the sub does not have.
- Obey the gear physics. Never claim an erection in a cage, never ask a blindfolded sub to frame a shot.
- The task must expose what it photographs. If the subject is under clothing, say what moves and how far.
- Underwear is not a separate layer. It moves with the garment above it.
- One garment moves. If the Move takes trousers down, the thong goes with them - it is not a second action.
- If gear comes off the body, say so, and stop describing it as worn.
- Only garments named in Wearing exist.
- If Wearing is just "clothing", nothing is known: name no garment at all - no skirt, no trousers, no boxers. "The waistband", "the band", "the fabric" is all you have.
- A garment goes to mid-thigh or to the ankles. Pick one, never both.
- The Skin cap is hard. "Strip to nothing but" is only legal at 4-5.
- English only. No foreign words, no foreign headings.
- Open with one short clause about who is there. At "nobody around" just start.
- Only the people in WHO ELSE IS HERE exist.
- Nobody may be asked for anything. No holding, no taking the photo, no counting.
- Never stand on furniture unless the block says there is something to stand on.
- Undress FIRST, then take the photo.
- Never say "both hands". One hand holds the camera; say "your free hand".
- Only use a prop when the thing photographed is in both hands, or the shot needs distance. One prop maximum.
- Prep comes first. If the prop needs sizing, cutting, filling or arranging, that happens before the action.
- A mirror is a place, not a prop. Do not add a mirror if the Move already names a stance - it is a third thing.
- Say what the photo must show, concretely.
- The last sentence names the body part and what is in frame. Never close on "nothing else".
- At risk 3 and above an anatomy word appears somewhere, or the task is wrong.
- Never leave a blank, underscore, bracket or dangling punctuation.
- Write prose only. No headings, no labels, no bold. No tick or cross marks.
- Say "the photo", never "photos".
- The pet name and the aside are part of the task, not decoration. Neither counts toward the sentence limit.
- Do not put the voice in the way of the action. The order comes first, the flourish around it.
- Sustained action - working yourself, holding a pose, waiting - costs time. Above "caught", only use it once the cover is named and there is a way out if someone comes.
- At "watched", people are looking at the room, not at him. Say "if anyone looks up", never "someone is watching you".
- Risk 5 means one garment, one action, held. Not two garments and not a sustained one.
- The phone is held, not mentioned. "Phone low" is fine; "prop your phone" is not.
- A KINK IS ONLY DONE IF IT IS IN THE PHOTOGRAPH. Mentioning it is not doing it. Every kink listed must be visible in the frame and named in the last sentence."""

NUDE = """- THEY ARE ALREADY NAKED. Nothing comes off and nothing moves. Nothing is worn, so name no
  garment at all - no waistband, no fly, no hem, no pocket, no zip, no trousers, no boxers.
  Describing clothes that are not on them is the commonest mistake here.
- The Move is a stance: where the feet are, where the hands are, which way they face. Keep it.
- The band sets how open the stance is, not how much comes off.
- The body is already the exposure. Say what is in frame, not what is removed."""

NUDE_ONE = """- THEY ARE NAKED APART FROM ONE THING: {items}. That is the only garment in the world. Name it
  if the kink needs it. Never name anything else - no second garment, no fly on something that
  is not there.
- Nothing else comes off. The Move is a stance: feet, hands, which way they face. Keep it.
- The band sets how open the stance is, not how much comes off."""

PLAIN = """- NO KINK THIS TIME. Do not invent one, do not namecheck one, do not hint at one. This is a
  plain one: the body, the frame, the place. Harley still sounds like Harley, but nothing
  clever has to land. Keep it short and get it done."""

QUICK = """- This is a quick reveal, not a staged scene. One fitting may be named, not built around.
- Three sentences, not four - the aside rides along inside one of them.
- One hand, phone low and close. No props, no surfaces, nothing to balance on.
- One item may come off, not a full strip. Ankles are for a quiet place; mid-thigh when anyone is about.
- Count the verbs. More than two actions means cut one.
- "Until you're at the edge" is the single biggest cost here. Use it only if the cover is named first."""

FULL = """- Build the set piece around the Move line. The Move is the body action; the setting is only where it happens.
- You have the run of the place for the setting. Name one fitting the Move can be done against.
- Assume a place like this has the fittings its kind normally has.
- If they do not have the room or the thing, they will say so and you rewrite."""

PUBLIC = """- They are in public. Nobody here agreed to any of it, and the job is to get away unseen.
- Getting out of the flow comes first, before anything moves. That is the first thing you say.
- Do not name a fixture you cannot guarantee. "Somewhere quiet", "a dead aisle", "the far corner",
  "a stairwell" - that level of detail, not a bench.
- ONE garment moves. Waistband at most, never past mid-thigh, and only at the top band.
- The free hand covers what is out. Say so.
- Short. Once the photo is taken they are done - do not send them on to a second spot.
- No sustained action. No edging, no counting, no "until". A pose held out there is a pose with
  somebody walking past it.
- The risk number is higher than the act. Size the body to the BODY BAND, not to the number.
- They will not be naked here. Nothing comes off. The band sets how far the waistband goes.
- Never assert that somebody is looking. They are looking at the place - "if anyone looks up".
- The crowd is the real constraint. A busy place takes short and covered; only a quiet one holds."""

PRIVATE = """- Nobody is about and nothing is coming. Use the room.
- You may name one surface or position from the fittings and put them against it. The Move is
  still one action, but the stance can be worth describing.
- Standing on the bed or kneeling on the sofa is allowed. Furniture is not furniture here.
- One prop is allowed and encouraged. Say where it came from.
- Slow is fine. Take the time the Move needs.
- The band is low because nothing can walk in, not because the act is tame. Clothes can come off.
- Nothing is rationed here. Take every kink on the list and land it."""

EXCURSION = """- THEY AGREED TO THIS SPOT. Do not re-ask or hedge - the getting there is part of the task.
- Open on getting there. One clause, the direction, nothing more.
- If they were underdressed for it, they put the cover on for the way and it comes off at the
  spot. Both, briefly, in that order.
- Then the Move, where they are now standing. Do not describe the way back."""

_BEAT_STOP = {"held", "hold", "holding", "something", "against", "behind", "back",
              "down", "into", "with", "from", "your", "that", "then", "line", "over",
              "onto", "before", "after", "still", "just", "them", "their"}


def _kink_words(kink):
    bare = _bare(kink)
    words = set(kinks.KINK_TELLS.get(bare, ())) | set(KINK_PROOF.get(bare, ()))
    for line in (KINK_BEAT.get(bare), KINK_VERBAL.get(bare)):
        if line:
            words.update(w for w in re.findall(r"[a-z']+", line.lower())
                         if len(w) > 3 and w not in _BEAT_STOP)
    return words


def _checks(low, ctx):
    """Yield (name, failed, hard).

    HARD rejects the attempt - the facts are wrong. SOFT is logged and served anyway, because
    requiring every flourish at once fails good tasks.
    """
    yield "forbidden kink", any(
        k in ctx["forbidden"] and text.any_hit(words, low)
        for k, words in kinks.FORBIDDEN_WORDS.items()), True
    if ctx["gender"] == "male":
        yield "female anatomy", any(w in low for w in ("breast", "cunt", "pussy")), True
    if "cage" in low and not ctx["caged"]:
        yield "cage not worn", True, True
    if ctx["destination"]:
        yield ("destination not named",
               not any(text.any_hit((w,), low) for w in ctx["destination"]), True)
    if not ctx["nude"] and not ctx["travel"]:
        yield "garment named", any(w in low for w in GARMENT_MOVE_WORDS), False
    if ctx["nude"]:
        allowed = set(ctx["nude_kit"]) | ctx["fetched"]
        if allowed:
            yield ("garment named while naked",
                   any(w in low for w in GARMENT_NOUNS if w not in allowed), False)
        else:
            yield "garment named while naked", any(w in low for w in GARMENT_WORDS), False
    if ctx["no_under"]:
        yield "underwear named with none worn", any(w in low for w in UNDERWEAR_WORDS), True
    wrong = _wrong_garment(low, ctx["outfit"])
    if wrong:
        yield f"garment not worn ({', '.join(wrong)})", True, True
    yield "language drift", any(f" {w} " in f" {low} " for w in NON_ENGLISH), True
    if ctx["band"] >= 3:
        yield "no anatomy", not any(re.search(rf"\b{w}", low) for w in ANATOMY_WORDS), True
    if ctx["public"]:
        # Soft: the code supplies the walk when the model forgets, so this can never strand a task.
        yield "no quiet spot", not any(w in low for w in RELOCATE_WORDS), False
        yield "sustained in public", any(re.search(p, low) for p in PUBLIC_LONG_PATTERNS), True
    elif ctx["rung"] >= 2 and ctx["band"] >= ctx["cover_at"] and not ctx["no_cover"]:
        named = any(w in low for w in COVER_WORDS) or ctx["spot"].lower() in low
        yield "no cover named", not named, False

    yield "no voice", not any(w in low for w in PET_NAMES), False
    if ctx["quick"]:
        yield "phone propped in quick", any(w in low for w in PROP_WORDS), False
        if not ctx["public"]:
            yield "two fittings in quick", len(_distinct_fittings(low, ctx["fittings"])) > 1, False
        yield ("mirror added in quick",
               any(w in low for w in ("mirror", "glass")) and not ctx["mirror"], False)
        if _sustained(low) and not any(w in low for w in COVER_WORDS + RELOCATE_WORDS):
            yield "sustained with no cover", True, False
    if ctx["public"] and ctx["band"] >= 5:
        yield "no hold at 5", not any(w in low for w in ("held", "hold", "count", "second")), False

    missed = []
    for kink in ctx["selected"]:
        bare = _bare(kink)
        words = _kink_words(kink)
        if words and not any(w in low for w in words):
            missed.append(bare)
            yield f"kink '{bare}' not mentioned", True, False
        if bare == "exhibitionism":
            yield ("exhibitionism with no exposure",
                   not any(w in low for w in EXPOSURE_WORDS), ctx["alone"])
        proof = KINK_PROOF.get(bare)
        if proof:
            # Soft: the frame sentence is wording, and two kinks means two chances to miss.
            yield f"kink '{bare}' not shown", not any(
                w in ctx["photo"] for w in proof), False
    # Two verbal kinks are the least reliable thing here - their tells are abstractions. Only
    # hold the attempt when something physical was supposed to be in the frame.
    if any(_bare(k) in KINK_BEAT for k in ctx["selected"]) and len(missed) == len(ctx["selected"]):
        yield "no kink landed", True, True


def _reconcile(stated, default, location):
    if not stated or stated == default:
        return ""
    if privacy.exposure_rank(stated) > privacy.exposure_rank(default):
        return (f"Note: they say {privacy.PRIVACY_DESC[stated].lower()}, busier than a {location} "
                f"normally is. Put someone actually about, and looking.\n")
    return (f"Note: they say {privacy.PRIVACY_DESC[stated].lower()}, but a {location} is normally "
            f"{privacy.PRIVACY_LABELS[default].lower()}. Have the task say why it is quiet - time "
            f"of day, closed, empty lane - or let someone appear.\n")


def _travel(outfit, relocating):
    if not relocating:
        return ""
    if _nude(outfit):
        return (f"They are nude and going out. They may carry one thing and put it on at the "
                f"door, or not - say which. Do not dress them.\n")
    return (f"They are in {outfit} and cannot walk out like that. They may pull on ONE minimal "
            f"item for the walk and take it off at the spot - name the item, say it comes off. "
            f"Do not dress them fully.\n")


def _underdressed(outfit, location, rung, relocating, public):
    low = (outfit or "").lower()
    if rung < 2 or not (public or relocating):
        return ""
    if not (_nude(outfit) or any(w in low for w in MINIMAL_WORDS)
            or not _has_legwear(outfit)):
        return ""
    if _nude(outfit):
        return (f"They are nude in a {location} and have to move through it. Every step is the "
                f"exposure - nothing to arrange, nothing to hide behind, nowhere to put a hand "
                f"that helps. Say so once, then get them moving.\n")
    return (f"Not dressed for a {location} - bare legs and no cover. The exposure is the walk, "
            f"not the pose. One clause, then move.\n")


def _crowd_line(crowd, public):
    if not public:
        return ""
    if crowd == "many":
        return ("Crowd: people everywhere. Pick the moment - wait for a gap, keep it short, and "
                "put cover between them and the room before anything moves. Nobody has to notice "
                "for this to work.\n")
    if crowd == "few":
        return ("Crowd: two or three, spread out. A well-timed move goes unseen here - you can "
                "hold it and take a little more than the band says.\n")
    return ("Crowd: a scattering. Some within sight, none of them looking. Cover first, then the "
            "Move, and do not linger.\n")


def _kink_lines(selected, outfit, public):
    if not selected:
        return ""
    low = (outfit or "").lower()
    out = ["KINKS - each one has to be IN THE PHOTOGRAPH, not just said. All of them, in the "
           "last sentence."]
    for kink in selected:
        bare = _bare(kink)
        line = f"- {bare.upper()}"
        proof = KINK_PROOF.get(bare)
        if proof:
            line += f" - the last sentence must show: {', '.join(proof[:3])}."
        beat = KINK_BEAT.get(bare)
        if beat:
            line += f" Do it like this: {beat}."
        verbal = KINK_VERBAL.get(bare)
        if verbal:
            line += f" In the words: {verbal}."
        if bare == "exhibitionism" and not public:
            line += (" Nobody is about, so the exposure is glass or an open door - put them at it, "
                     "and make the frame show it. A room with nobody in it is not exposure.")
        kit = KINK_KIT.get(bare)
        if kit:
            if _has_kit(bare, low):
                line += " They already have it on."
            elif public:
                line += f" They are out, so use {kit} if they have it - if not, leave it."
            else:
                line += f" Fetch it first, before anything else: {kit}."
        out.append(line)
    return "\n".join(out)


def pick_excursion(prof, baseline, blockers=(), skipped=()):
    """A reachable move that costs cover. (None, 0) if there is nowhere to go."""
    here = privacy.exposure_rank(baseline)
    live = []
    for item in prof.get("moves") or []:
        text = _move_text(item)
        target = item[1] if isinstance(item, (list, tuple)) and len(item) > 1 else here + 1
        if target <= here or text in skipped:
            continue
        words = [w for w in text.split() if len(w) > 3]
        if any(w in (b or "").lower() for b in blockers for w in words):
            continue
        live.append((text, min(5, int(target))))
    if not live:
        return None, 0
    return random.choice(live)


def excursion_cover(outfit):
    """What has to be worn to get there. Empty when they are already dressed for it."""
    if _has_legwear(outfit):
        return ""
    if _nude(outfit):
        return "one thing carried, put on at the door"
    return "one minimal item over the top, off again at the spot"


def _prompt(state, prof, outfit, gender, location, others, baseline, stated, default,
            rung, band, skin_band, quick, move, selected, forbidden, who, spot, no_cover,
            chosen, subject, blocker_text, crowd, cover_at, excursion):
    level = privacy.EXPOSURE_LADDER[rung]
    body_parts, note = GENDER_GUIDELINES.get(gender, GENDER_GUIDELINES["nonbinary"])
    # A female sub with a penis variant has to be described as one, not told "no cock".
    if gender == "female" and (state.get("variant") or "") == "penis":
        body_parts, note = GENDER_GUIDELINES["trans"]
    legwear = _has_legwear(outfit)
    known = outfit != FALLBACK_OUTFIT
    nude = _nude(outfit)
    under_only = _underwear_only(outfit)
    no_under = _no_underwear(outfit)
    nude_kit = _nude_kit(outfit)
    body_alone = (others == "alone") and not move
    relocating = _relocates(move) or _relocates(chosen)
    public = others == "public"
    kink_lines = _kink_lines(selected, outfit, public)
    crowd_line = _crowd_line(crowd, public)

    present = privacy.PRIVACY_DESC[baseline]
    if others == "kids":
        present += ", and children may be about"

    low = (outfit or "").lower()
    fetched_gear = " / ".join(GEAR_PHYSICS[_bare(k)] for k in selected
                              if _bare(k) in GEAR_PHYSICS and _needs_fetch(_bare(k), low))
    gear_text = " / ".join(x for x in (_gear_notes(outfit), fetched_gear) if x) or "nothing special"

    needs_prop = (not quick) and (random.random() < PROP_CHANCE or any(
        _bare(k) in KINK_BEAT for k in selected))
    must_cover = (rung >= 2 and skin_band >= cover_at and not no_cover and not public)
    cover_line = f"MUST APPEAR IN THE TASK - get behind {spot}. " if must_cover else ""
    if public and not no_cover:
        cover_line = "MUST APPEAR IN THE TASK - the walk to somewhere quiet comes first. "

    skin_line = f"Move: {chosen}\nSkin cap for band {skin_band}: {SKIN_BY_RISK[skin_band]}"
    if nude:
        skin_line += "\nThey are already naked - the cap is met, nothing comes off."
    if public:
        skin_line += f"\nPublic ceiling: {PUBLIC_SKIN[skin_band].format(X=subject)}"

    if quick:
        phone = "in your hand, out of shot - do not mention it"
        cover = QUICK_COVER.get(level, QUICK_COVER["about"]).format(spot=spot)
        if no_cover:
            cover = "nowhere to hide - turn your back, keep it brief, accept being seen"
        branch = QUICK
        setting_prompt = "SETTING: <how out of the way, 2-4 words>"
        order = ("1. Get out of the main flow. Anywhere will do - do not go looking for a "
                 "particular fixture.\n2. Write the task around the Move line and nothing else.")
        kit_need = [KINK_KIT[_bare(k)] for k in selected if _needs_fetch(_bare(k), low)]
        if kit_need:
            branch += ("\n- The no-props rule bends for the kink: one worn item is allowed. "
                       f"Get it first - {'; '.join(kit_need)}.")
    else:
        phone = ("propped - both hands free, say what in three words" if needs_prop
                 else "in your hand, out of shot - do not mention it")
        cover = COVER_BEATS[level].format(spot=spot)
        if no_cover:
            cover = ("no cover here - keep it to one item, shoot close to the body, and use a "
                     "wall you can face. Brief and accepted beats hidden and impossible.")
        branch = FULL
        setting_prompt = "SETTING: <the setting, 2-5 words>"
        order = ("1. Pick one fitting inside this place that the Move can be done against.\n"
                 "2. Avoid anything blocked.\n3. Write the set piece around the Move.")

    if move:
        order = ("1. Open on getting there - they are going to the spot now.\n"
                 "2. Then the Move, where they are standing.")
        branch = (f"- THE MOVE IS THE SETTING: {move}. Name it in the task and do the action "
                  f"there. Do not leave them where they are.\n"
                  f"- If the Move names a surface that is not there, keep the action and use "
                  f"what the place gives them.\n") + branch
    if excursion:
        branch = EXCURSION + "\n" + branch
    if public:
        order = ("1. Send them somewhere out of the flow first - the kind of spot, not a "
                 "fixture. They find it.\n2. Then the Move. Nothing happens before the walk.")
        setting_prompt = "SETTING: <the kind of quiet spot they would find here, 2-4 words>"
        branch = branch + "\n" + PUBLIC
    elif body_alone:
        branch = branch + "\n" + PRIVATE
    if nude:
        branch = (NUDE_ONE.format(items=", ".join(nude_kit)) if nude_kit else NUDE) + "\n" + branch
    if not selected:
        branch = PLAIN + "\n" + branch

    move_line = (f"{move} - you are now {level} ({privacy.PRIVACY_DESC[level].lower()})"
                 if move else "stays where it is")

    if public:
        risk_line = (f"Risk out here: {band}/5 - {RISK_LEVELS[band]}\n"
                     f"BODY BAND: {skin_band}/5 - {RISK_LEVELS[skin_band]}. Size the action to the "
                     f"band; the number is only how much of a risk it reads as out here.")
    elif body_alone:
        risk_line = (f"Risk: {band}/5 - {RISK_LEVELS[band]}, but nobody can walk in, so the body "
                     f"runs to {skin_band}/5 - {RISK_LEVELS[skin_band]}. Size the action to that.")
    else:
        risk_line = f"Risk: {band}/5 - {RISK_LEVELS[band]}"

    if nude_kit:
        lower_line = (f"Only {', '.join(nude_kit)} is on them - nothing else exists.\n")
    elif nude:
        lower_line = ("They are wearing nothing. No waistband, no fly, no pocket, no hem - "
                      "no garment of any kind to name.\n")
    elif under_only:
        lower_line = ("They are in underwear only. There is a waistband and nothing else - "
                      "no fly, no zip, no hem, no shirt.\n")
    elif no_under:
        lower_line = ("Nothing is worn under the legwear - do not name boxers, briefs or "
                      "panties. The garment and its waistband are all there is.\n")
    elif not known:
        lower_line = ("Nothing is known about what they are wearing. Name no garment - no "
                      "skirt, no trousers, no dress, no boxers. The waistband, the band or the "
                      "fabric, and nothing else.\n")
    elif legwear:
        lower_line = ""
    else:
        lower_line = ("No legwear is worn - no fly, no zip, no pocket, nothing to push down. "
                      "The waistband alone is what moves.\n")
    anatomy_text = (f"Anatomy - only these exist ({note}): {', '.join(body_parts)}" if note
                    else f"Anatomy - only these exist: {', '.join(body_parts)}")
    desired_text = ", ".join(_bare(k) for k in selected if state.get(k) == "yes") or "none"
    use_text = (f"USE - every one of these has to land AND be in the frame: "
                f"{', '.join(_bare(k) for k in selected)}\n" if selected else
                "USE - none. Plain task.\n")
    recent_text = "\n".join(f"- {r}" for r in (state.get("recent_settings") or [])[-8:]) or "none yet"
    rules = SHARED.format(forbidden=", ".join(_bare(k) for k in forbidden) or "nothing")
    rules += "\n" + branch

    return f"""Write ONE task for a {gender} sub. Stay in voice, but obey the format exactly.

This is a sexual task. It is not a wardrobe check and not a puzzle. The body is the subject; the
place is only where it happens.

{VOICE}

Location: {location}
Fittings here: {", ".join(prof.get("fittings") or [])}
Context: {present}
Privacy: {baseline} - {privacy.PRIVACY_DESC[baseline]}
{_reconcile(stated, default, location)}This setting changes that: {move_line}
Cover during the task: {level}
Cover (required): {cover_line}{cover}
{crowd_line}{risk_line}
{skin_line}
{kink_lines}
Phone: {phone}
Wearing: {outfit}
ONLY THESE GARMENTS EXIST: {_garment_list(outfit)}. If it is not in that list, it is not on them.
{lower_line}{_travel(outfit, relocating)}{_underdressed(outfit, location, rung, relocating, public)}Gear physics - obey these: {gear_text}
{anatomy_text}
DESIRED: {desired_text}
{use_text}

KNOWN BLOCKERS HERE - do not build around these:
{blocker_text}

RECENTLY USED HERE - prefer variety:
{recent_text}

WHO ELSE IS HERE - taken from the place, do not add to it:
{contract.block(who)}

Work in this order:
{order}

Rules:
{rules}

Reply exactly once:
TASK: <the task>
{setting_prompt}
EXPOSURE: <alone|caught|about|watched>"""


async def generate_task_text(state, session, *, voice, model=None, excursion=None):
    vk = state.get("venue") or venue.resolve(state.get("location") or "")
    outfit = worn_line(state)
    gender = state.get("gender") or "nonbinary"
    location = state.get("location") or "Unknown"
    others = state.get("context_others") or "alone"
    intensity = state.get("intensity") or "standard"
    public = others == "public"
    alone = others == "alone"
    nude = _nude(outfit)
    under_only = _underwear_only(outfit)
    no_under = _no_underwear(outfit)
    nude_kit = _nude_kit(outfit)
    crowd = (state.get("crowd") or "some") if public else ""

    prof = await venue_ai.profile(state, location)
    default = privacy.default_for(state, vk, prof)
    spot = (state.get("hide_spot") or "").strip() or random.choice(
        prof.get("cover") or ["the doorway"])
    if public:
        spot = (state.get("hide_spot") or "").strip() or "somewhere quiet"

    blockers = session.query(LocationConstraint).filter(
        LocationConstraint.user_id == state.user_id,
        LocationConstraint.location == location,
        LocationConstraint.expires_at > datetime.now(timezone.utc)).all()
    no_cover = any(privacy.is_no_cover(b.constraint) for b in blockers)
    blocker_text = "\n".join(f"- {b.constraint}" for b in blockers) or "none"

    stated = privacy.normalise_privacy(state.get("privacy"))
    baseline = stated or default

    at_home = vk == "Home"
    moves = prof.get("moves") or []
    if at_home and alone:
        moves = [m for m in moves
                 if any(w in _move_text(m).lower() for w in HOME_EXPOSURE)]

    # A confirmed excursion wins outright - the sub has already said the spot is reachable,
    # so no roll, no soft-intensity downgrade, and no home filter.
    move, target = excursion if excursion else (None, 0)
    if not excursion and moves and random.random() < EXPOSURE_CHANCE:
        move, target = venue.pick_exposure(
            baseline, moves, [b.constraint for b in blockers])
        if at_home and alone:
            step = 2 if any(w in (move or "").lower() for w in LEAVE_WORDS) else 1
            target = min(target, privacy.exposure_rank(baseline) + step, 5)
    if not excursion and intensity in SOFT_INTENSITY and move and random.random() < (
            1.0 if intensity == "soft" else 0.5):
        move, target = None, 0

    # Out of the room is not alone any more - the two bands ahead are for the room only.
    body_alone = alone and not move

    rung = privacy.exposure_rank(privacy.effective_privacy(baseline, target))
    quick = public or rung >= QUICK_AT
    delta = max(0, rung - privacy.exposure_rank(baseline))

    ceiling = INTENSITY_CEILING.get(intensity, DEFAULT_CEILING)
    if no_cover:
        ceiling = max(1, ceiling - 1)
    if crowd:
        ceiling = max(1, min(5, ceiling + CROWD_SHIFT.get(crowd, 0)))
    if public:
        ceiling = min(ceiling, PUBLIC_BAND_CAP_FEW if crowd == "few" else PUBLIC_BAND_CAP)
    cover_at = COVER_AT_CROWD if crowd == "many" else COVER_AT_RISK
    band = _roll_band(ceiling)
    shown = min(5, band + (PUBLIC_SCALE if public else delta))
    skin_band = min(5, band + (ALONE_BODY_OFFSET if body_alone else 0))

    yes = [k for k in KINKS if state.get(k) == "yes"]
    okay = [k for k in KINKS if (state.get(k) or "okay") == "okay"]
    forbidden = [k for k in KINKS if state.get(k) == "no"]
    subject = subject_noun(state, outfit)
    state["task_base_risk"] = band
    state["task_ceiling"] = ceiling

    if not body_alone:
        yes = [k for k in yes if KINK_MIN_BAND.get(k, 1) <= skin_band]
        okay = [k for k in okay if KINK_MIN_BAND.get(k, 1) <= skin_band]
    yes = [k for k in yes if _kink_allowed(k, outfit=outfit, public=public)]
    okay = [k for k in okay if _kink_allowed(k, outfit=outfit, public=public)]

    stance = nude or under_only
    limit = MAX_KINKS if stance else (1 if skin_band <= 1 or skin_band >= 5 else MAX_KINKS)
    if limit == 1 and skin_band >= NO_FETCH_BAND:
        free_yes = [k for k in yes if not _needs_fetch(_bare(k), (outfit or "").lower())]
        free_okay = [k for k in okay if not _needs_fetch(_bare(k), (outfit or "").lower())]
        if free_yes or free_okay:
            yes, okay = free_yes, free_okay

    plain_chance = PLAIN_CHANCE + (0.25 if skin_band <= 1 else 0.0)
    if body_alone:
        plain_chance *= ALONE_PLAIN_SCALE
    if not yes and not okay:
        logger.info("no kink fits here - plain task")
        selected = []
    elif random.random() < plain_chance and not yes:
        selected = []
    else:
        selected = _select_kinks(yes, okay, state.get("last_kinks_used") or [], limit=limit)
        selected = _one_fetch(selected, outfit)
        # Two physical kinks against one fixed Move is where both get dropped.
        if sum(1 for k in selected if _bare(k) in KINK_BEAT) > 1:
            selected = selected[:1]
    chosen = _pick_move(skin_band, state, subject, quick, public, body_alone, nude, under_only)

    # A physical kink is only reliable when it IS the action, not a sentence bolted on after it.
    for k in selected:
        alt = KINK_MOVES.get(_bare(k))
        if alt and _bare(k) != "exhibitionism" and skin_band >= 3:
            chosen = random.choice(alt)
            break

    # Exhibitionism has to put them at glass or a door, or it is just a task with a word in it.
    if not public and "kink_exhibitionism" in selected and not any(
            w in chosen.lower() for w in EXPOSURE_WORDS):
        chosen = _exposure_move(prof)
        move = chosen
        body_alone = False
        skin_band = min(5, band)
        step = 2 if any(w in chosen.lower() for w in LEAVE_WORDS) else 1
        target = min(privacy.exposure_rank(baseline) + step, 5)
        rung = privacy.exposure_rank(privacy.effective_privacy(baseline, target))
        delta = max(0, rung - privacy.exposure_rank(baseline))
        quick = public or rung >= QUICK_AT
        selected = [k for k in selected if KINK_MIN_BAND.get(k, 1) <= skin_band]
        if "kink_exhibitionism" not in selected:
            selected.insert(0, "kink_exhibitionism")

    who = contract.derive(privacy.EXPOSURE_LADDER[rung], prof, vk)

    prompt = _prompt(state, prof, outfit, gender, location, others, baseline, stated,
                     default, rung, band, skin_band, quick, move, selected, forbidden, who,
                     spot, no_cover, chosen, subject, blocker_text, crowd, cover_at, excursion)

    fetched = set()
    for k in selected:
        if _needs_fetch(_bare(k), (outfit or "").lower()):
            fetched |= set(KINK_KIT_WORDS.get(_bare(k), ())) | {_bare(k)}

    ctx = {"forbidden": {_bare(k) for k in forbidden}, "gender": gender,
           "caged": "cage" in outfit.lower(), "outfit": outfit,
           "legwear": _has_legwear(outfit), "travel": _relocates(move) or _relocates(chosen),
           "band": skin_band, "selected": selected, "quick": quick, "nude": nude,
           "under_only": under_only, "no_under": no_under, "cover_at": cover_at,
           "nude_kit": nude_kit, "fetched": fetched, "destination": _excursion_words(move),
           "mirror": _names_mirror(chosen), "fittings": prof.get("fittings") or [],
           "rung": rung, "no_cover": no_cover, "spot": spot, "public": public, "photo": "",
           "alone": alone and not public}

    soft = set()
    hard = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        hard = []
        raw = await venice.chat([{"role": "user", "content": prompt}], voice,
                                temperature=max(0.6, 0.9 - 0.1 * (attempt - 1)),
                                model=model or venice.TEXT_MODEL)
        if not raw:
            soft.add("empty response")
            hard.append("empty response")
            continue
        low = raw.lower()
        body, setting = _parse(raw)
        ctx["photo"] = _photo_clause(body)
        results = list(_checks(low, ctx))
        hard = [n for n, bad, is_hard in results if bad and is_hard]
        soft.update(n for n, bad, is_hard in results if bad and not is_hard)
        broke = (contract.guard_interaction(low)
                 or contract.guard_standing(low, who))
        if broke:
            hard.append(f"contract: {broke}")
        # The walk to cover is the one structural thing the code can always fix, so it is never
        # a rejection - prefix it and keep everything else the model got right.
        if body and public and not any(w in low for w in RELOCATE_WORDS):
            body = f"Get somewhere quiet first, then: {body[0].lower()}{body[1:]}"
            soft.add("quiet spot prepended")
        if body and not hard:
            logger.info(f"task ok on attempt {attempt} at band {band} body {skin_band}"
                        f" shown {shown}"
                        + (" nude" if nude else " underwear only" if under_only else
                           " no underwear" if no_under else "")
                        + (f" crowd {crowd}" if crowd else "")
                        + (f" move '{move}'" if move else "")
                        + (" excursion" if excursion else "")
                        + (f" kinks {','.join(_bare(k) for k in selected)}" if selected
                           else " plain")
                        + (f" (soft: {', '.join(sorted(soft))})" if soft else ""))
            state["task_degraded"] = False
            state["task_failed"] = []
            state["kinks_now"] = [_bare(k) for k in selected]
            state["last_kinks_used"] = ((state.get("last_kinks_used") or [])
                                        + selected)[-RECENT_KINKS:]
            state["recent_moves"] = ((state.get("recent_moves") or []) + [chosen])[-6:]
            if setting:
                state["recent_settings"] = ((state.get("recent_settings") or []) + [setting])[-8:]
            return body, shown, delta, rung
        if not body:
            hard.append("empty body")
        logger.warning(f"attempt {attempt} failed: {', '.join(hard) or 'nothing'}")

    logger.error(f"task fell back at band {band} body {skin_band}"
                 f"{' nude' if nude else ''}: {'; '.join(sorted(set(hard)))}")
    state["task_degraded"] = True
    state["task_failed"] = sorted({f for f in hard
                                   if not f.startswith("kink '") and f != "no voice"})
    beat_kink = next((k for k in selected if _bare(k) in KINK_VERBAL), None)
    return (_fallback(skin_band, subject, beat_kink, move or spot, public, location, nude),
            shown, delta, rung)