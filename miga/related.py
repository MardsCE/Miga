"""How much of a query shows up in a result: a cheap way to notice an engine that answers with anything.

On 107 searches whose answer was known, none of the 124 results that share nothing with the query had it; of those with half of its words or
more, 36% did.
"""
import re
import unicodedata
from urllib.parse import unquote

ASK_OTHERS = 0.2        # if the closest result is under this, the other engines are asked too
DOUBTFUL = 0.35         # and under this, the agent is warned
FOUND = 0.5             # from this on, there is no doubt that the engine understood

OPERATORS = re.compile(r"\b(site|inurl|intitle|filetype):\S+|(?<!\S)-\w+|\b(OR|AND)\b")
# Chinese, Japanese, Korean, Thai, Lao, Burmese and Khmer: words are not separated, or carry endings. Compared by pairs of characters.
UNSPACED = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]+")


def fold(s):
    s = "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))
    return unicodedata.normalize("NFC", s)      # NFKD also takes Korean syllables apart


def terms(query):
    """(starts of words, pairs of characters) that tell what the query is about."""
    query = OPERATORS.sub(" ", query)
    pairs = {w[i:i + 2] for w in UNSPACED.findall(fold(query)) for i in range(max(1, len(w) - 1))}
    every = [w for w in re.findall(r"[^\W_]+", UNSPACED.sub(" ", query)) if len(w) > 1 or w.isdigit()]
    words = [w for w in every if len(w) > 3 or w.isupper() or any(c.isdigit() for c in w)]
    if len(words) + len(pairs) < 3:
        words = every
    # Without the last letters, so that plurals and endings do not count as different words.
    return {w if len(w) < 6 else w[:max(5, len(w) - 3)] for w in map(fold, words)}, pairs


def share(wanted, result):
    """From 0, nothing in common, to 1. A query with nothing to compare gets 1: there is no reason to doubt."""
    words, pairs = wanted
    if not words and not pairs:
        return 1.0
    text = fold(f"{result.get('title') or ''} {result.get('content') or ''} {unquote(result.get('url') or '')}")
    there = " " + " ".join(re.findall(r"[^\W_]+", text))
    return (sum(f" {w}" in there for w in words) + sum(p in text for p in pairs)) / (len(words) + len(pairs))


def closest(query, results):
    wanted = terms(query)
    return max((share(wanted, r) for r in results), default=0.0)
