# core/tables/anatomy.py
"""What a male sub has, and what each garment does when it moves.

Male-only. Female and trans fall back through `classify()` returning what it can
and the brief simply carrying less; nothing here should crash on a female outfit.

`classify()` is the single place a garment word becomes a fact. Audit reads its
output, so a bug here shows up as a wrong finding rather than a wrong task.
"""

import re

# Parts a male sub can be described as having. Nothing outside this may appear.
MALE_PARTS = ("cock", "balls", "arse", "ass", "chest", "flat chest", "abs",
              "hip", "thigh", "sternum", "waist", "crack")

# Words that mean a male is being written as female.
FEMALE_ONLY = ("breast", "breasts", "cunt", "pussy", "cleavage", "labia",
               "vulva", "mound")

# Allowed on a male as garments even though they read female.
FEM_OK_GARMENTS = ("bra", "panties", "thong", "knickers", "stockings", "tights")

UPPER = ("shirt", "t-shirt", "tee", "top", "tank", "vest", "hoodie", "jumper",
         "sweatshirt", "polo", "button-up", "blouse", "jacket", "coat")

LOWER = ("trouser", "trousers", "jean", "jeans", "shorts", "jogger", "joggers",
         "sweatpant", "sweatpants", "legging", "leggings", "chino", "chinos",
         "cargo", "skirt", "kilt")

UNDERWEAR = ("boxer", "boxers", "brief", "briefs", "trunk", "trunks", "jock",
             "thong", "panties", "knickers", "pants", "underwear")

GEAR = ("cage", "chastity", "plug", "collar", "cuffs", "rope", "blindfold",
        "heels", "leash", "harness")

# What "opening it" means, per garment. Keys are matched on the word stem.
REVEAL = {
    "trouser": "fly open and waistband down to mid-thigh, underwear with it",
    "jean": "fly open and waistband down to mid-thigh, underwear with it",
    "chino": "fly open and waistband down to mid-thigh, underwear with it",
    "cargo": "fly open and waistband down to mid-thigh, underwear with it",
    "short": "waistband down to mid-thigh, underwear with it",
    "jogger": "waistband down to mid-thigh, underwear with it",
    "sweatpant": "waistband down to mid-thigh, underwear with it",
    "legging": "waistband down to mid-thigh, underwear with it",
    "skirt": "hem gathered up and held at the waist",
    "kilt": "hem gathered up and held at the waist",
    "shirt": "hem up and held clear of the waistband",
    "t-shirt": "hem up and held clear of the waistband",
    "tee": "hem up and held clear of the waistband",
    "top": "hem up and held clear of the waistband",
    "tank": "hem up and held clear of the waistband",
    "vest": "hem up and held clear of the waistband",
    "hoodie": "hem up and held clear of the waistband",
    "jumper": "hem up and held clear of the waistband",
    "polo": "hem up and held clear of the waistband",
    "boxer": "waistband eased down",
    "brief": "waistband eased down",
    "trunk": "waistband eased down",
    "thong": "waistband eased aside",
    "panties": "waistband eased aside",
    "knicker": "waistband eased aside",
}

# Garments that would need pulling on to step outside in.
TRAVEL_SUITABLE = ("trouser", "jean", "chino", "cargo", "short", "jogger",
                   "sweatpant", "legging", "shirt", "t-shirt", "hoodie", "jumper")

_COVER_ORDER = ("robe", "towel", "dressing gown", "apron")


def _has(word, text):
    return re.search(rf"\b{re.escape(word)}", text) is not None


def classify(outfit):
    """Read an outfit string into facts. Word-stem matching, case-blind."""
    low = (outfit or "").lower()
    found = {
        "upper": [w for w in UPPER if _has(w, low)],
        "lower": [w for w in LOWER if _has(w, low)],
        "underwear": [w for w in UNDERWEAR if _has(w, low)],
        "gear": [w for w in GEAR if _has(w, low)],
        "cover": [w for w in _COVER_ORDER if w in low],
    }
    found["legwear"] = bool(found["lower"])
    found["caged"] = "cage" in found["gear"] or "chastity" in found["gear"]
    found["bare_legs"] = not found["lower"]
    found["nude"] = not found["upper"] and not found["lower"] and not found["underwear"]
    return found


def subject(facts):
    """What the shot is of. Cage wins over cock; bare legs means waistband only."""
    if facts["caged"]:
        return "cage"
    if facts["nude"]:
        return "cock"
    if facts["bare_legs"] and not facts["underwear"]:
        return "waistband"
    return "cock"


def reveal_for(word):
    """How a single garment moves. Empty if unknown."""
    low = (word or "").lower()
    for stem, how in REVEAL.items():
        if stem in low:
            return how
    return ""


def moving_garment(facts, want):
    """The one garment a task should move. want is 'upper' or 'lower'."""
    order = ("lower", "underwear", "upper") if want == "lower" else ("upper", "lower")
    for group in order:
        if facts[group]:
            return facts[group][0]
    return ""


def travel_item(facts):
    """One minimal thing to pull on for a step outside, or empty."""
    for word in facts["lower"] + facts["upper"]:
        if any(s in word for s in TRAVEL_SUITABLE):
            return word
    return ""