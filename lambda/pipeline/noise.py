"""
pipeline/noise.py — zero-cost noise gate (greetings, thanks, chit-chat).

Kept identical in behaviour to the V1 gate so noise handling doesn't
regress; now lives in exactly one place.
"""

NOISE_PHRASES = {
    "ok", "okay", "thanks", "thank you", "ty", "thx", "hi", "hello",
    "good morning", "good afternoon", "good evening", "bye", "ciao",
    "lol", "haha", "k", "np", "no problem", "got it", "noted", "sure",
    "great", "awesome", "cool", "perfect", "nice", "wow",
    "good morning everyone", "good morning team", "good morning all",
    "good afternoon everyone", "good afternoon team",
    "good evening everyone", "good evening team",
    "hey everyone", "hey team", "hey all", "hi everyone", "hi team",
    "hello everyone", "hello team",
}
NOISE_PREFIXES = ("good morning", "good afternoon", "good evening", "good night")
ACTION_KEYWORDS = frozenset((
    "?", "broken", "error", "fix", "help", "how", "why", "what", "when",
    "where", "issue", "problem", "not working", "failed", "add", "remove",
    "update",
))


def is_noise(message: str) -> bool:
    clean = (message or "").strip().lower().rstrip("!.,?").strip()
    if not clean:
        return True
    if clean in NOISE_PHRASES:
        return True
    if any(clean.startswith(p) for p in NOISE_PREFIXES):
        return True
    if len(clean.split()) <= 3 and not any(kw in clean for kw in ACTION_KEYWORDS):
        return True
    return False
