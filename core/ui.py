# core/ui.py
"""Data behind the keyboards. No telegram import - harleybot builds the markup."""

from .tables.kinks import KINK_CATEGORIES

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

CONTEXT_OPTIONS = {
    "alone": "Alone", "partner": "Partner Home", "roommates": "Roommates",
    "parents": "Family", "kids": "Kids Present", "friends": "Friends Over",
    "public": "Public/Strangers",
}

KINK_LEVELS = {
    "no": {"emoji": "X", "name": "No", "desc": "Hard limit"},
    "okay": {"emoji": "O", "name": "Okay", "desc": "Allowed"},
    "yes": {"emoji": "Y", "name": "Yes", "desc": "Desired"},
}

__all__ = ["OUTFIT_OPTIONS", "CONTEXT_OPTIONS", "KINK_LEVELS", "KINK_CATEGORIES"]