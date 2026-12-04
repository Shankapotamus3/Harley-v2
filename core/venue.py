"""What each kind of place is like.

Classification, shelter class, staff, typical fittings, and the default rung of
the exposure ladder. intake.py calls resolve(); nothing else should.

Fittings are the ordinary furniture a place of this kind has. They are not
promises - a given branch may lack one, which is what the "Not possible" button
is for. They exist so the model can name something plausible without inventing a
shop that sells hat stands.

The privacy surface lives in privacy.py. It is re-exported here lazily so the two
modules can import each other without a cycle.
"""

import random

from . import text as _text

GENERIC = "Generic"

# Longest alias wins, so "coffee shop" beats "shop".
VENUE_ALIASES = {
    "Home": ("home", "house", "flat", "apartment", "bedroom", "living room",
             "kitchen", "bathroom", "my place"),
    "Hotel": ("hotel", "motel", "hostel", "b&b", "airbnb", "room service"),
    "Bar": ("bar", "pub", "tavern", "cocktail", "wine bar", "brewery", "nightclub"),
    "Restaurant": ("restaurant", "diner", "bistro", "cafe", "café", "coffee shop",
                   "brasserie", "takeaway"),
    "Gym": ("gym", "fitness", "weights room", "leisure centre"),
    "Cinema": ("cinema", "movie", "theatre", "theater", "screening", "picture house"),
    "Supermarket": ("supermarket", "grocery", "shopping", "mall", "corner shop",
                    "convenience store", "sainsbury", "tesco", "aldi", "lidl"),
    "Park": ("park", "garden", "common", "woods", "forest", "playing field"),
    "Beach": ("beach", "shore", "seafront", "coast", "promenade"),
    "Train": ("train", "railway", "carriage", "platform", "tube"),
    "Bus": ("bus", "coach", "bus stop"),
    "Plane": ("plane", "aircraft", "flight", "cabin"),
    "Airport": ("airport", "terminal", "departure lounge", "gate"),
    "Library": ("library", "reading room"),
    "Museum": ("museum", "gallery", "exhibition"),
    "Pool": ("pool", "swimming", "lido", "leisure pool"),
    "Sauna": ("sauna", "steam room", "spa"),
    "Work": ("work", "office", "workplace", "cubicle", "desk job"),
    "Vehicle": ("car", "vehicle", "van", "motorhome", "back seat"),
    "Retail Store": ("shop", "retail", "boutique", "store", "clothes shop"),
    "Church": ("church", "cathedral", "chapel"),
    "Doctor": ("doctor", "clinic", "dentist", "hospital", "waiting room", "surgery"),
    "Bowling": ("bowling", "ten pin", "lanes", "concourse"),
    "Arcade": ("arcade", "amusement", "arcades", "coin-op"),
    "Studio": ("studio", "photography studio", "rehearsal room"),
    "Rooftop": ("rooftop", "roof terrace", "roof"),
    "Launderette": ("launderette", "laundrette", "laundromat", "washing"),
    "Casino": ("casino", "gaming floor", "craps", "roulette", "poker room",
               "slot machines", "slots", "betting shop", "bookmaker", "bingo"),
}

_ALIAS_INDEX = {a: k for k, aliases in VENUE_ALIASES.items() for a in aliases}
_ALIAS_WORDS = tuple(_ALIAS_INDEX)

# How much is physically available to get behind.
# none = open ground. thin = one thing, if they move. good = something solid.
VENUE_SHELTER = {
    "Home": "good", "Hotel": "good", "Work": "good", "Library": "good",
    "Museum": "good", "Supermarket": "good", "Retail Store": "good",
    "Launderette": "good", "Bar": "good", "Restaurant": "good", "Gym": "good",
    "Bowling": "good", "Arcade": "thin", "Cinema": "thin", "Park": "thin",
    "Beach": "thin", "Airport": "thin", "Train": "thin", "Bus": "thin",
    "Plane": "thin", "Pool": "thin", "Sauna": "thin", "Church": "thin",
    "Doctor": "thin", "Rooftop": "none", "Vehicle": "thin", "Studio": "good",
    "Casino": "thin",
    GENERIC: "thin",
}

# Whether somebody works here and would be in the room. Colleagues are not staff.
VENUE_STAFF = {
    "Supermarket": True, "Retail Store": True, "Bar": True, "Restaurant": True,
    "Gym": True, "Cinema": True, "Pool": True, "Hotel": True, "Airport": True,
    "Library": True, "Museum": True, "Launderette": True, "Doctor": True,
    "Bowling": True, "Arcade": True, "Sauna": True, "Plane": True,
    "Casino": True,
    "Home": False, "Work": False, "Park": False, "Beach": False, "Train": False,
    "Bus": False, "Vehicle": False, "Church": False, "Rooftop": False,
    "Studio": False,
    GENERIC: False,
}

VENUE_PRIVACY = {
    "Home": "alone", "Hotel": "alone", "Studio": "alone",
    "Vehicle": "caught", "Work": "caught", "Sauna": "caught",
    "Doctor": "caught", GENERIC: "caught",
    "Gym": "about", "Pool": "about", "Bar": "about", "Restaurant": "about",
    "Cinema": "about", "Rooftop": "about", "Bowling": "about",
    "Arcade": "about", "Beach": "about", "Park": "about",
    "Supermarket": "watched", "Retail Store": "watched", "Library": "watched",
    "Museum": "watched", "Airport": "watched", "Launderette": "watched",
    "Church": "watched",
    # A craps table has a crowd around it and the pit staff watch the room.
    "Casino": "watched",
    "Train": "about", "Bus": "about", "Plane": "about",
}

VENUE_FITTINGS = {
    "Home": ("kitchen counter", "bathroom mirror", "shower", "bed", "sofa",
             "dining chair", "wardrobe mirror", "hallway", "stairs", "window"),
    "Hotel": ("bed", "bathroom mirror", "shower", "bath", "wardrobe", "desk chair",
              "window", "corridor", "lift"),
    "Bar": ("bar counter", "bar stool", "high table", "corner booth",
            "corridor to the toilets", "fire door", "terrace", "coat hooks"),
    "Restaurant": ("table", "booth seat", "cutlery", "corridor to the toilets",
                   "cloakroom", "bar area", "street doorway"),
    "Gym": ("changing bench", "locker", "shower cubicle", "mirror wall",
            "squat rack", "treadmill", "water fountain"),
    "Cinema": ("back row", "aisle step", "screen glow", "corridor to the toilets",
               "foyer", "poster wall", "stairwell"),
    "Supermarket": ("aisle shelving", "changing room", "toilets", "loading bay",
                    "car park", "trolley", "freezer aisle"),
    "Park": ("bench", "tree trunk", "hedge", "bandstand", "path", "gate", "bins"),
    "Beach": ("dune grass", "breakwater rock", "beach hut", "lifeguard post",
              "shoreline", "promenade railing"),
    "Train": ("vestibule", "fold-down table", "window", "luggage rack",
              "toilet cubicle", "platform bench"),
    "Bus": ("back seat", "window", "handrail", "upper deck", "bus shelter"),
    "Plane": ("window seat", "tray table", "cabin aisle", "blanket",
              "toilet cubicle"),
    "Airport": ("gate seating", "boarding desk", "toilets", "moving walkway",
                "window over the apron"),
    "Library": ("stack aisle", "reading table", "study carrel", "returns trolley",
                "window seat"),
    "Museum": ("gallery bench", "plinth", "alcove", "stairwell", "cloakroom",
               "roped-off corner"),
    "Pool": ("changing cubicle", "poolside lounger", "lane rope", "showers",
             "spectator bench"),
    "Sauna": ("wooden bench", "towel hook", "glass door", "water bucket"),
    "Work": ("desk", "office chair", "meeting room table", "stairwell", "kitchen",
             "photocopier", "window", "lift"),
    "Vehicle": ("driver seat", "back seat", "boot", "wing mirror", "dashboard",
                "car park", "roadside"),
    "Retail Store": ("changing room", "rail", "mirror", "stockroom", "trolley",
                     "till"),
    "Church": ("pew", "porch", "font", "side aisle", "hymn book"),
    "Doctor": ("waiting room chair", "exam couch", "screen", "sink", "magazine"),
    "Bowling": ("lane boards", "ball return", "seating", "concourse", "arcade",
                "car park"),
    "Arcade": ("cabinet", "change machine", "dark corner", "bench"),
    "Studio": ("backdrop roll", "stool", "softbox", "tripod", "changing screen"),
    "Rooftop": ("parapet", "vent housing", "stairwell door", "aerial mast"),
    "Launderette": ("washing machine", "dryer", "folding table", "plastic chair",
                    "window"),
    "Casino": ("bank of slot machines", "craps table", "roulette table",
               "carpeted aisle", "cashier cage", "bar", "toilets", "lift lobby"),
    GENERIC: ("doorway", "corner", "window", "mirror", "floor", "wall"),
}

_KEYS = set(VENUE_ALIASES) | {GENERIC}
for _name, _table in (("shelter", VENUE_SHELTER), ("staff", VENUE_STAFF),
                      ("privacy", VENUE_PRIVACY), ("fittings", VENUE_FITTINGS)):
    assert _KEYS == set(_table), f"{_name} table drift: {_KEYS ^ set(_table)}"
del _name, _table


def resolve(location):
    """Venue key from free text. Longest alias wins; unknown places are Generic."""
    found = _text.hits(_ALIAS_WORDS, (location or "").strip().lower())
    return _ALIAS_INDEX[found[0]] if found else GENERIC


def shelter(venue_key):
    return VENUE_SHELTER.get(venue_key, VENUE_SHELTER[GENERIC])


def has_staff(venue_key):
    return VENUE_STAFF.get(venue_key, False)


def privacy(venue_key):
    return VENUE_PRIVACY.get(venue_key, VENUE_PRIVACY[GENERIC])


def fittings(venue_key):
    return VENUE_FITTINGS.get(venue_key, VENUE_FITTINGS[GENERIC])


def standable(venue_key):
    """Fittings a sub could plausibly get up on. contract owns the vocabulary."""
    from .contract import NOT_STANDABLE, STANDABLE
    out = []
    for f in fittings(venue_key):
        low = f.lower()
        if any(w in low for w in STANDABLE) and not any(w in low for w in NOT_STANDABLE):
            out.append(f)
    return tuple(out)


def pick_exposure(baseline, moves, blockers):
    """One profile move that raises the rung. (move, target) or (None, 0)."""
    base = __getattr__("exposure_rank")(baseline)
    pool = []
    for item in moves or []:
        try:
            move, target = str(item[0]).strip(), int(item[1])
        except (TypeError, ValueError, IndexError):
            continue
        if not move or target <= base:
            continue
        low = move.lower()
        if any(b and (b.lower() in low or low in b.lower()) for b in (blockers or ())):
            continue
        pool.append((move, min(3, target)))
    return random.choice(pool) if pool else (None, 0)


_PRIVACY_ATTRS = {"PRIVACY_LEVELS", "PRIVACY_LABELS", "PRIVACY_DESC", "EXPOSURE_LADDER",
                  "LEGACY_PRIVACY", "COVER_WORDS", "normalise_privacy", "exposure_rank",
                  "effective_privacy", "at_least", "is_public", "is_no_cover",
                  "baseline", "default_for"}


def __getattr__(name):
    """Facade over privacy - lazy, so the import cycle resolves either way round."""
    if name in _PRIVACY_ATTRS:
        from . import privacy as _privacy
        return getattr(_privacy, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
