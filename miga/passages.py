"""Splits pages into passages and picks the ones that match a query (BM25, by words and by fragments of words)."""
import math
import re
import unicodedata
from collections import Counter
from typing import NamedTuple

SIZE = 400                 # characters per passage
LONGEST_ROW = 1400         # a heading that is longer is not one, and every passage under it would carry it
WHOLE_TABLE = 4000         # a matching table up to this size is returned complete
MAX_TERMS = 64             # query words considered
FRAGMENTS = 2              # how much more the fragments of words count than the whole words
SAME = 0.8                 # with this share of its words in one already chosen, and no new figure, it only repeats it
RULE = re.compile(r"^\|[-:| ]++\s*$")
FIGURE = re.compile(r"\d+(?:[.,:/]\d+)*")
SENTENCE_END = re.compile(r"[.!?…][\"'”’»)\]]*(?:\[\d+\])*\s+|[。！？][」』”）]*")
REFERENCES = re.compile(r"^(references|bibliography|citations|sources|notes|footnotes|further reading|external links|see also|"
                        r"referencias|bibliograf[ií]a|notas|enlaces externos|v[eé]ase tambi[eé]n)\b", re.I)
# Chinese, Japanese, Korean, Thai, Lao, Burmese and Khmer do not separate words, or give them endings: compared by pairs of characters.
_CJK = r"\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff"
UNSPACED, SPACED = re.compile(f"[{_CJK}]+"), re.compile(rf"[^\W{_CJK}]+")
BREAKS, SPACED_BREAKS = re.compile(r"\W+"), re.compile(rf"[\W{_CJK}]+")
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
        if line[0] == "#" and len(line) <= LONGEST_ROW and (m := re.match(r"#{1,6} +(.+)", line)):
            flush()
            heading, goes_on, i = m[1].strip(), False, i + 1
        elif line.startswith("|"):
            flush()
            goes_on = False
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                if not RULE.match(lines[i]):
                    # Not with an expression: it tries every space of a run again, and half a million of them in a row would stop the service for minutes.
                    *cells, last = lines[i].split("|")
                    rows.append("|".join([*map(str.strip, cells), last.lstrip()])[:LONGEST_ROW])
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


def fragments(word):
    """Its pieces of four letters, ends included: enough to find `gotas` in `gota`, `refrigerated` in `refrigerator` and `hipertensión` in `hypertension`."""
    word = f" {word} "
    return [word[i:i + 4] for i in range(max(1, len(word) - 3))]


def bm25(units, lengths):
    """A score for each passage. units: for each thing that is looked for, how many times each passage has it."""
    scores, n, mean = [0.0] * len(lengths), len(lengths), sum(lengths) / max(len(lengths), 1) or 1
    room = [1.2 * (0.25 + 0.75 * length / mean) for length in lengths]
    for times in units:
        if df := n - times.count(0):
            idf = 2.2 * math.log(1 + (n - df + 0.5) / (df + 0.5))
            for i, tf in enumerate(times):
                if tf:
                    scores[i] += idf * tf / (tf + room[i])
    return scores


def score(query, passages):
    """How well each passage matches the query, by its words and by the fragments of them. Its title and heading count too; they are looked at
    once per section, which most passages share."""
    def look(s):        # (its words, each between spaces of its own; the text, if it has pairs of characters to count; how many of both)
        s = fold(s)
        if s.isascii() or not UNSPACED.search(s):
            spaced = f" {BREAKS.sub('  ', s)} "
            return spaced, "", len(spaced.split())
        spaced = f" {SPACED_BREAKS.sub('  ', s)} "
        found = spaced.split()
        return spaced, s, len(found) + len(s) - sum(map(len, found))

    sections = {key: look(" ".join(key)) for key in {(p.context, p.heading) for p in passages}}
    texts, unspaced, lengths = [], [], []
    for p in passages:
        above, body = sections[p.context, p.heading], look(p.body)
        texts.append(above[0] + body[0])
        unspaced.append(f"{above[1]}\n{body[1]}")
        lengths.append(above[2] + body[2])
    terms = list(dict.fromkeys(words(query)))
    terms = ([t for t in terms if t not in STOPWORDS] or terms)[:MAX_TERMS]
    spaced = [t for t in terms if not UNSPACED.match(t)]        # the others are pairs of characters
    whole = bm25(([s.count(t) for s in unspaced] if UNSPACED.match(t) else [s.count(f" {t} ") for s in texts] for t in terms), lengths)
    if not spaced:
        return whole
    parts = bm25(([s.count(f) for s in texts] for f in dict.fromkeys(f for t in spaced for f in fragments(t))), [len(s) for s in texts])
    most, most_parts = max(whole, default=0) or 1, max(parts, default=0) or 1
    return [a / most + FRAGMENTS * b / most_parts for a, b in zip(whole, parts)]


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
    """[(index, text)] of the best passages, best first, that `measure` up to `budget`. Out: those that share nothing with the query, those
    that repeat another and, once half the budget is spent, those that score under `weak` of what the best one does. (Not before: when one
    passage repeats the question word for word, the one with the answer may be far below it.) `start` puts the first one in, whatever it scores:
    a page begins by saying what it is, often with the fact itself in other words."""
    scores = [s * (0.5 if p.reference else 1) for s, p in zip(score(query, passages), passages)]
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
