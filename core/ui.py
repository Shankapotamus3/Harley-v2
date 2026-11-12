# core/ui.py
"""Data behind the keyboards. No telegram import - harleybot builds the markup."""

from .tables.kinks import KINK_CATEGORIES
from .venue import GENERIC

OUTFIT_OPTIONS = {
    "casual": {"name": "Casual", "male_items": ["t-shirt", "jeans", "boxers"],
               "female_items": ["t-shirt", "leggings", "panties"]},
    "formal": {"name": "Formal", "male_items": ["button-up", "dress pants", "tie"],
               "female_items": ["blouse", "skirt", "bra"]},
    "athletic": {"name": "Athletic", "male_items": ["tank", "shorts", "compression"],
                 "female_items": ["sports bra", "shorts", "panties"]},
    "lounge": {"name": "Lounge", "male_items": ["hoodie", "sweatpants", "boxers"],
               "female_items": ["hoodie", "leggings", "panties"]},
    "minimal": {"name": "Underwear Only", "male_items": ["boxers"],
                "female_items": ["bra", "panties"]},
    "custom": {"name": "Custom", "male_items": [], "female_items": []},
}

# (label, venue key, the follow-up question). The key decides shelter, staff, fittings and
# default rung; the answer only enriches the profile.
LOCATION_OPTIONS = {
    "home": ("Home", "Home", "Which room, and what are you up to?"),
    "work": ("Work", "Work", "Where at work, and is anyone about?"),
    "hotel": ("Hotel", "Hotel", "Your room, or somewhere shared?"),
    "vehicle": ("Car or van", "Vehicle", "Parked where?"),
    "shopping": ("Shops", "Supermarket", "Which shop, and how busy is it?"),
    "food": ("Bar or cafe", "Bar", "Which place, and how busy?"),
    "gym": ("Gym", "Gym", "Which part of the gym, and who's there?"),
    "outdoors": ("Park or street", "Park", "Which park or street, and how many people?"),
    "transport": ("Train, bus or station", "Train", "Which service, and how full?"),
    "other": ("Somewhere else", GENERIC, "What kind of place is it?"),
}

PRESENT_OPTIONS = {
    "alone": "Alone",
    "company": "Friends or partner",
    "public": "Public",
}

KINK_LEVELS = {
    "no": {"emoji": "X", "name": "No", "desc": "Hard limit"},
    "okay": {"emoji": "O", "name": "Okay", "desc": "Allowed"},
    "yes": {"emoji": "Y", "name": "Yes", "desc": "Desired"},
}

# (key, label, description, risk band). Order is the scale. The band is the ceiling -
# public scales the number shown, never the band.
INTENSITY_LEVELS = [
    ("soft", "Soft", "A 1. Clothing shifted aside, nothing off.", 1),
    ("gentle", "Gentle", "A 2. One quick moment, nothing leaves the waistband.", 2),
    ("standard", "Standard", "A 3. The usual - some skin, held long enough to shoot.", 3),
    ("harsh", "Harsh", "A 4. Out properly, mid-thigh, nothing in the way.", 4),
    ("brutal", "Brutal", "A 5. Everything that needs to be out, held.", 5),
]
INTENSITY_SHIFT = {k: b for k, _, _, b in INTENSITY_LEVELS}
INTENSITY_LABEL = {k: n for k, n, _, _ in INTENSITY_LEVELS}
INTENSITY_DESC = {k: d for k, _, d, _ in INTENSITY_LEVELS}
DEFAULT_INTENSITY = "standard"

__all__ = ["OUTFIT_OPTIONS", "LOCATION_OPTIONS", "PRESENT_OPTIONS", "KINK_LEVELS",
           "KINK_CATEGORIES", "INTENSITY_LEVELS", "INTENSITY_SHIFT", "INTENSITY_LABEL",
           "INTENSITY_DESC", "DEFAULT_INTENSITY"]