"""Splits pages into passages and picks the ones that match a query (BM25)."""
import math
import re
import unicodedata
from collections import Counter
from typing import NamedTuple

SIZE = 400                 # characters per passage
LONGEST_ROW = 1400
WHOLE_TABLE = 4000         # a matching table up to this size is returned complete
MAX_TERMS = 64             # query words considered
SAME = 0.8                 # with this share of its words in one already chosen, and no new figure, it only repeats it
RULE = re.compile(r"^\|[-:| ]+\|?\s*$")
FIGURE = re.compile(r"\d+(?:[.,:/]\d+)*")
SENTENCE_END = re.compile(r"[.!?…][\"'”’»)\]]*(?:\[\d+\])*\s+|[。！？][」』”）]*")
REFERENCES = re.compile(r"^(references|bibliography|citations|sources|notes|footnotes|further reading|external links|see also|"
                        r"referencias|bibliograf[ií]a|notas|enlaces externos|v[eé]ase tambi[eé]n)\b", re.I)
# Chinese, Japanese, Korean, Thai, Lao, Burmese and Khmer do not separate words, or give them endings: compared by pairs of characters.
_CJK = r"\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff"
UNSPACED, SPACED = re.compile(f"[{_CJK}]+"), re.compile(rf"[^\W{_CJK}]+")
STOPWORDS = frozenset(
    "a an and are as at be been but by did do does for from had has have he her his how i if in into is it its me my of on or our "
    "she so than that the their them they this to was we were what when where which who whom whose why will with you your "
    "al como con cual cuando de del donde el ella en era es esta este fue ha la las lo los mas o para pero por que quien se sin "
    "son su sus un una y".split())


class Passage(NamedTuple):
    heading: str            # of its section; empty if it only repeats the title
    body: str
    context: str            # title and headings, used only to score
    table: str | None       # the whole table this piece belongs to
    reference: bool         # inside a list of references
    goes_on: bool           # continues the passage before it

    @property
    def text(self):         # what the agent reads
        return f"{self.heading}\n{self.body}" if self.heading else self.body


class _Marks(dict):
    """For str.translate: takes accents away. Learns each character the first time it sees it, except the rare ones, which could fill memory."""

    def __missing__(self, c):
        to = None if unicodedata.combining(chr(c)) else c
        if c < 0x10000:
            self[c] = to
        return to


MARKS = _Marks()


def fold(s):
    s = s.lower()
    if not s.isascii():
        s = unicodedata.normalize("NFC", unicodedata.normalize("NFKD", s).translate(MARKS))     # NFKD also takes Korean apart
    return re.sub(r"(?<=\d),(?=\d)", "", s) if "," in s else s


def words(s):
    s = fold(s)
    if s.isascii():
        return re.findall(r"\w+", s)
    return SPACED.findall(s) + [run[i:i + 2] for run in UNSPACED.findall(s) for i in range(max(1, len(run) - 1))]


def _parts(line):
    """A long line in pieces of up to SIZE characters that end with a sentence or, failing that, with a word."""
    start = 0
    while len(line) - start > SIZE:
        ends = [m.end() for m in SENTENCE_END.finditer(line, start, start + SIZE)]
        cut = ends[-1] if ends else line.rfind(" ", start, start + SIZE) + 1 or start + SIZE
        yield line[start:cut]
        start = cut
    yield line[start:] + "\n"


def split(text, title=""):
    """Prose in pieces of about SIZE characters under their heading; tables by rows, each piece with its header row."""
    out, heading, buffer, goes_on = [], "", "", False

    def add(body, table=None, goes_on=False):
        out.append(Passage("" if heading == title else heading, body, f"{title} {heading}", table, bool(REFERENCES.match(heading)), goes_on))

    def flush():
        nonlocal buffer, goes_on
        if buffer.strip():
            add(buffer, goes_on=goes_on)
            goes_on = True
        buffer = ""

    lines = [line for line in text.split("\n") if line.strip()]
    i = 0
    while i < len(lines):
        line = lines[i]
        if line[0] == "#" and (m := re.match(r"#{1,6} +(.+)", line)):
            flush()
            heading, goes_on, i = m[1].strip(), False, i + 1
        elif line.startswith("|"):
            flush()
            goes_on = False
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                if not RULE.match(lines[i]):
                    rows.append(re.sub(r"\s*\|\s*", "|", lines[i])[:LONGEST_ROW])
                i += 1
            if not rows:
                continue
            whole = "\n".join(rows)
            whole = (f"{heading}\n{whole}" if heading else whole) if len(whole) <= WHOLE_TABLE else None
            header, piece = rows[0], ""
            for row in rows[1:] or [""]:
                if piece and len(piece) + len(row) > SIZE:
                    add(f"{header}\n{piece}", whole)
                    piece = ""
                piece += row + "\n"
            add(f"{header}\n{piece}", whole)
        else:
            for part in _parts(line) if len(line) > SIZE else (line + "\n",):
                if buffer and len(buffer) + len(part) > SIZE:
                    flush()
                buffer += part
            i += 1
    flush()
    return out


def bm25(query, passages):
    """A score for each passage. Its title and heading count too; they are looked at once per section, which most passages share."""
    def look(s):        # (text, if it has pairs of characters to count; words; how many)
        s = fold(s)
        if s.isascii() or not UNSPACED.search(s):
            spaced = re.findall(r"\w+", s)
            return "", Counter(spaced), len(spaced)
        spaced = SPACED.findall(s)
        return s, Counter(spaced), len(spaced) + len(s) - sum(map(len, spaced))

    sections = {key: look(" ".join(key)) for key in {(p.context, p.heading) for p in passages}}
    docs = [(look(p.body), sections[p.context, p.heading]) for p in passages]
    lengths = [body[2] + section[2] for body, section in docs]
    n, mean = len(docs), sum(lengths) / max(len(docs), 1) or 1
    terms = list(dict.fromkeys(words(query)))
    terms = ([t for t in terms if t not in STOPWORDS] or terms)[:MAX_TERMS]
    scores = [0.0] * n
    for w in terms:
        if UNSPACED.match(w):       # a pair of characters
            times = [body[0].count(w) + section[0].count(w) for body, section in docs]
        else:
            times = [body[1].get(w, 0) + section[1].get(w, 0) for body, section in docs]
        if df := n - times.count(0):
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for i, tf in enumerate(times):
                if tf:
                    scores[i] += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * lengths[i] / mean))
    return scores


def cost(text):
    """Its length, with Chinese and the like counted twice: each character says more, and costs a model two to four times as much."""
    return len(text) if text.isascii() else len(text) + sum(map(len, UNSPACED.findall(text)))


def gist(text):
    """(pairs of words that follow one another, figures): enough to tell whether another text says the same."""
    w = words(text)
    return set(zip(w, w[1:])), set(FIGURE.findall(text))


def repeats(new, old):
    """Whether what has the gist `old` already says nearly all of `new` in the same words, and every figure."""
    return bool(new[0]) and new[1] <= old[1] and len(new[0] & old[0]) >= SAME * len(new[0])


def select(query, passages, budget, weak=0.0, measure=len, start=False):
    """[(index, text)] of the best passages, best first, that `measure` up to `budget`. Out: those that share no word with the query, those
    that repeat another and, once half the budget is spent, those that score under `weak` of what the best one does. (Not before: when one
    passage repeats the question word for word, the one with the answer may be far below it.) `start` puts the first one in, whatever it scores:
    a page begins by saying what it is, often with the fact itself in other words."""
    scores = [s * (0.5 if p.reference else 1) for s, p in zip(bm25(query, passages), passages)]
    chosen, tables, said, half = [], set(), [], budget / 2
    top = max(scores, default=0)
    if start and top > 0:
        scores[0] = top + 1
    for i in sorted(range(len(passages)), key=lambda i: -scores[i]):
        if scores[i] <= 0 or budget <= 0 or (scores[i] < weak * top and budget <= half):
            break
        p = passages[i]
        if p.table in tables:
            continue
        text = p.text
        if p.table and measure(p.table) <= max(budget, measure(text)):
            text = p.table
        if (size := measure(text)) > budget and chosen:
            continue
        new = gist(text)
        if any(repeats(new, old) for old in said):
            continue
        if text is p.table:
            tables.add(p.table)
        said.append(new)
        chosen.append((i, text))
        budget -= size
    return chosen


def best(query, pages, budget, **how):
    """For each page (title, text), what it says about the query, in the order it says it. Passages that follow one another arrive as one.
    `how` is for `select`."""
    pieces = [(n, p) for n, (title, text) in enumerate(pages) for p in split(text, title)]
    out, last = [[] for _ in pages], None
    for i, text in sorted(select(query, [p for _, p in pieces], budget, **how)):
        n, p = pieces[i]
        if p.goes_on and last == i - 1:
            out[n][-1] += p.body
        else:
            out[n].append(text)
        last = i
    return [[t.rstrip() for t in texts] for texts in out]
