"""Self-harm keyword check. Every piece of text a person types or selects goes through is_risky()
before it is saved or sent to the AI provider.

LIMITATION: keyword matching is a safety net, not a classifier. It misses indirect phrasing
("I can't see a way forward"), other languages, slang and typos, and it can flag harmless text
("this bug is killing me" does not match, but "I want to die laughing" does). A match is treated
as a reason to offer human support, never as a diagnosis. Review and extend these patterns with
people who have clinical expertise before any real deployment.
"""

import re

PATTERNS = [
    r"\bkill(ing)? my ?self\b",
    r"\bkms\b",
    r"\bsuicid",
    r"\bend (it all|my life|things)\b",
    r"\btake my (own )?life\b",
    r"\bwant(ed)? to die\b",
    r"\bwish i (was|were) dead\b",
    r"\bbetter off (dead|without me)\b",
    r"\bno (reason|point) (to live|in living)\b",
    r"\bdon'?t want to (be here|live|wake up)( anymore)?\b",
    r"\bself[- ]?harm",
    r"\b(hurt(ing)?|harm(ing)?|cut(ting)?) my ?self\b",
    r"\boverdos(e|ing)\b",
]

# Softer signs of distress. These don't block anything: they only add a Find support button to the AI's answer.
DISTRESS_PATTERNS = [
    r"\b(hopeless|helpless|worthless)\b",
    r"\bno way (forward|out)\b",
    r"\bcan'?t (cope|go on)\b",
    r"\bcan'?t (do|take) (this|it) any ?more\b",
    r"\b(i'?m|i am|they'?re) (falling apart|breaking down)\b",
    r"\bpanic attacks?\b",
    r"\bdepress(ed|ion)\b",
]

_RISKY = re.compile("|".join(PATTERNS), re.IGNORECASE)
_DISTRESS = re.compile("|".join(DISTRESS_PATTERNS), re.IGNORECASE)


def is_risky(text):
    # Normalise curly apostrophes so "don’t" matches "don't".
    return bool(_RISKY.search((text or "").replace("’", "'")))


def sounds_distressed(text):
    return bool(_DISTRESS.search(text.replace("’", "'")))
