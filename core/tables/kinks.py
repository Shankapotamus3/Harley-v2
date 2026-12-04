"""Kink categories, the words that show one is present, and a phrase to aim at.

Tuned for a male sub: cbt means balls, feminization means panties and skirt,
anal means plug. Each phrase is a fragment the brief offers as a target so the
model has something concrete rather than a category name.
"""

from .. import text as _text

KINK_CATEGORIES = {
    "kink_exposure": ("Exposure", "Being seen or photographed"),
    "kink_humiliation": ("Humiliation", "Verbal degradation"),
    "kink_degradation": ("Degradation", "Being treated as inferior"),
    "kink_bondage": ("Bondage", "Restraint"),
    "kink_pain": ("Pain", "Impact play"),
    "kink_service": ("Service", "Serving, chores"),
    "kink_edging": ("Edging", "Orgasm denial"),
    "kink_watersports": ("Watersports", "Pee play"),
    "kink_exhibitionism": ("Exhibitionism", "Public exposure"),
    "kink_roleplay": ("Roleplay", "Scenarios"),
    "kink_petplay": ("Pet Play", "Animal roleplay"),
    "kink_feminization": ("Feminization", "Forced fem"),
    "kink_cbt": ("CBT", "Cock and ball torture"),
    "kink_breathplay": ("Breath Play", "Choking"),
    "kink_sensory": ("Sensory", "Blindfolds"),
    "kink_temperature": ("Temperature", "Ice, heat, wax"),
    "kink_marking": ("Marking", "Body writing"),
    "kink_spanking": ("Spanking", "Slapping"),
    "kink_nipple": ("Nipple", "Nipple play"),
    "kink_anal": ("Anal", "Ass play"),
    "kink_gags": ("Gags", "Mouth restriction"),
    "kink_social_media": ("Social Media", "Online exposure"),
}

# If none of these appear, the kink was named but not actually done.
KINK_TELLS = {
    "exposure": ("seen", "watching", "looking", "audience", "spotted", "noticed"),
    "humiliation": ("embarrass", "humiliat", "ashamed", "silly", "fool", "ridiculous"),
    "degradation": ("degrad", "cheap", "slut", "whore", "object", "beg", "lesser"),
    "bondage": ("tie", "rope", "bind", "cuff", "restrain", "knot"),
    "pain": ("ache", "sting", "bite", "throb", "hurt", "burn"),
    "service": ("serve", "fetch", "carry", "chore", "hold it for", "wait on"),
    "edging": ("edge", "don't come", "denial", "stop before", "hold it back"),
    "watersports": ("piss", "pee", "wet yourself"),
    "exhibitionism": ("exposed", "out in the open", "anyone could", "in public"),
    "roleplay": ("pretend", "imagine you're", "play the part", "act like"),
    "petplay": ("pet", "puppy", "kitten", "collar", "on all fours", "paw"),
    "feminization": ("panties", "skirt", "feminine", "sissy", "bra", "stockings"),
    "cbt": ("squeeze", "pull", "weight", "slap your balls", "balls"),
    "breathplay": ("breath", "choke", "hold your breath"),
    "sensory": ("blindfold", "can't see", "in the dark"),
    "temperature": ("cold", "ice", "wax", "heat", "chilled"),
    "marking": ("write", "marker", "written on", "scribble"),
    "spanking": ("slap", "spank", "smack", "strike"),
    "nipple": ("nipple", "pinch", "clamp"),
    "anal": ("plug", "inside you", "arse", "ass"),
    "gags": ("gag", "mouth full", "can't speak", "muffled"),
    "social_media": ("post", "upload", "share online", "caption"),
}

# What to aim at. One is offered in the brief as the target beat.
KINK_PHRASES = {
    "exposure": ("held where anyone turning would see",
                 "out long enough for someone to look twice",
                 "in the open with nothing between it and the room"),
    "humiliation": ("and a line about how stupid this looks",
                    "with the thing you'd hate being caught doing",
                    "held like you're being shown off and know it"),
    "degradation": ("and say what you are while it's out",
                    "with one word for yourself, out loud",
                    "held low, like it's not worth more than that"),
    "bondage": ("one hand behind your back",
                "wrist held against your hip",
                "worked with the wrong hand on purpose"),
    "pain": ("squeeze until it aches before the shot",
             "a nip to the skin you can still feel",
             "held past comfortable"),
    "service": ("and something fetched or carried on the way",
                "done as a chore, not a treat",
                "with a thing held for her the whole time"),
    "edging": ("worked to the edge and stopped",
               "left wanting, hands off at the last second",
               "and a count of how many times you stopped"),
    "watersports": ("and say whether you could go right now",
                    "held with the need to piss behind it",
                    "with a line about being desperate"),
    "exhibitionism": ("in the open, no excuse ready",
                      "where the only cover is not being looked at",
                      "held like it's normal to be doing this here"),
    "roleplay": ("as if you're meant to be doing it here",
                 "with a role in your head and a line from it",
                 "played straight, no giggling"),
    "petplay": ("on all fours, face low",
                "with the thing held up like it's being presented",
                "and one sound, not a word"),
    "feminization": ("and say what you're wearing underneath",
                     "with the waistband showing something you'd not pick",
                     "held like it suits you"),
    "cbt": ("balls squeezed and held until the shot",
            "cock and balls both out and weighed in the hand",
            "pulled clear and held taut"),
    "breathplay": ("and hold your breath for the shot",
                   "with a count you have to finish",
                   "and no breathing until it's taken"),
    "sensory": ("eyes shut, aimed blind",
                "in the dark with the flash off",
                "blind and told to guess the framing"),
    "temperature": ("something cold against the skin",
                    "with the skin already raised",
                    "and say how cold it is"),
    "marking": ("with the word written where it shows",
                "and read out what it says",
                "marked before the shot, still legible"),
    "spanking": ("cheek reddened first",
                 "with the sting still fresh",
                 "and a count of the slaps in the caption"),
    "nipple": ("nipple pinched and held",
               "both pinched and the shot taken after",
               "held until it's sore"),
    "anal": ("plug seated and the base showing",
             "and say how full it is",
             "held with the plug working against you"),
    "gags": ("something in the mouth, muffled",
             "and one sound instead of a sentence",
             "gagged before the shot is taken"),
    "social_media": ("and a caption ready to post",
                     "framed so it could go up as it is",
                     "and say where you'd post it"),
}

# Words that give a kink away when the sub has said no to it.
# Matched on word boundaries - "edge" must not fire on "ledge", "post" not on "posture".
# cbt is left out on purpose: "balls" is in almost every task and would always fire.
FORBIDDEN_WORDS = {
    "marking": ("write", "marker", "sharpie", "draw on", "body writing",
                "written", "label"),
    "watersports": ("pee", "piss", "urine", "wet yourself"),
    "breathplay": ("choke", "strangle", "suffocate", "hold your breath"),
    "social_media": ("post", "upload", "instagram", "twitter", "facebook",
                     "share online"),
    "bondage": ("rope", "tied", "bound", "cuffs", "restrain"),
    "anal": ("plug", "inside you"),
    "gags": ("gag", "gagged"),
    "sensory": ("blindfold", "eyes shut", "can't see", "in the dark"),
    "pain": ("sting", "ache", "throb", "nip"),
    "nipple": ("nipple", "pinch", "clamp"),
    "temperature": ("ice", "wax", "frozen"),
    "edging": ("edge", "edging", "don't come", "denial"),
    "feminization": ("panties", "sissy", "feminine", "stockings"),
    "petplay": ("all fours", "puppy", "kitten", "crawl", "paw"),
    "roleplay": ("pretend", "act like", "role"),
    "humiliation": ("humiliat", "embarrass", "ridiculous"),
    "degradation": ("slut", "whore", "degrad"),
    "service": ("fetch", "chore"),
}


def tell_words(keys):
    """Flatten the tells for a set of kinks."""
    return tuple(w for k in keys for w in KINK_TELLS.get(k, ()))


def phrase_for(key):
    import random
    return random.choice(KINK_PHRASES.get(key, ("",)))


def forbidden_hits(text, forbidden_keys):
    """Kinks leaked in the text that the sub has ruled out."""
    low = (text or "").lower()
    hits = []
    for key in forbidden_keys:
        for word in FORBIDDEN_WORDS.get(key, ()):
            if _text.any_hit((word,), low):
                hits.append((key, word))
                break
    return hits
