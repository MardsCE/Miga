"""Splits pages into passages and picks the ones that match a query (BM25)."""
import math
import re
import unicodedata
from collections import Counter
from typing import NamedTuple

SIZE = 700                 # characters per passage
WHOLE_TABLE = 4000         # a matching table up to this size is returned complete
MAX_TERMS = 64             # query words considered
RULE = re.compile(r"^\|[-:| ]+\|?\s*$")
REFERENCES = re.compile(r"^(references|bibliography|citations|sources|notes|footnotes|further reading|external links|see also|"
                        r"referencias|bibliograf[ií]a|notas|enlaces externos|v[eé]ase tambi[eé]n)\b", re.I)
STOPWORDS = frozenset(
    "a an and are as at be been but by did do does for from had has have he her his how i if in into is it its me my of on or our "
    "she so than that the their them they this to was we were what when where which who whom whose why will with you your "
    "al como con cual cuando de del donde el ella en era es esta este fue ha la las lo los mas o para pero por que quien se sin "
    "son su sus un una y".split())


class Passage(NamedTuple):
    text: str               # what the agent reads
    context: str            # title and headings, used only to score
    table: str | None       # the whole table this piece belongs to
    reference: bool         # inside a list of references


def words(s):
    s = "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))
    s = re.sub(r"(?<=\d),(?=\d)", "", s)
    return re.findall(r"[\u3040-\u30ff\u3400-\u9fff]|\w+", s)     # Chinese and Japanese, by character


def split(text, title=""):
    """Prose in pieces of about SIZE characters under their heading; tables by rows, each piece with its header row."""
    out, heading, buffer = [], "", ""

    def add(body, context="", table=None):
        shown = f"{heading}\n{body}" if heading else body
        out.append(Passage(shown, f"{title} {heading} {context}", table, bool(REFERENCES.match(heading))))

    def flush():
        nonlocal buffer
        if buffer.strip():
            add(buffer.strip())
        buffer = ""

    lines = [line for line in text.split("\n") if line.strip()]
    i = 0
    while i < len(lines):
        line = lines[i]
        if m := re.match(r"#{1,6} +(.+)", line):
            flush()
            heading, i = m[1].strip(), i + 1
        elif line.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                if not RULE.match(lines[i]):
                    rows.append(re.sub(r"\s*\|\s*", "|", lines[i])[:SIZE * 2])
                i += 1
            if not rows:
                continue
            whole = "\n".join(rows)
            whole = (f"{heading}\n{whole}" if heading else whole) if len(whole) <= WHOLE_TABLE else None
            header, piece = rows[0], ""
            for row in rows[1:] or [""]:
                if piece and len(piece) + len(row) > SIZE:
                    add(f"{header}\n{piece.strip()}", table=whole)
                    piece = ""
                piece += row + "\n"
            add(f"{header}\n{piece.strip()}".strip(), table=whole)
        else:
            for part in (line[k:k + SIZE] for k in range(0, len(line), SIZE)):
                if buffer and len(buffer) + len(part) > SIZE:
                    flush()
                buffer += part + "\n"
            i += 1
    flush()
    return out


def bm25(query, texts):
    docs = [Counter(words(t)) for t in texts]
    lengths = [sum(d.values()) for d in docs]
    n, mean = len(docs), sum(lengths) / max(len(docs), 1) or 1
    terms = list(dict.fromkeys(words(query)))
    terms = ([t for t in terms if t not in STOPWORDS] or terms)[:MAX_TERMS]
    scores = [0.0] * n
    for w in terms:
        df = sum(w in d for d in docs)
        if df:
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for i, d in enumerate(docs):
                if tf := d[w]:
                    scores[i] += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * lengths[i] / mean))
    return scores


def select(query, passages, budget):
    """[(index, text)] of the best passages, best first, within `budget` characters. Those sharing no word are left out."""
    scores = bm25(query, [f"{p.context}\n{p.text}" for p in passages])
    scores = [s * (0.5 if p.reference else 1) for s, p in zip(scores, passages)]
    chosen, tables = [], set()
    for i in sorted(range(len(passages)), key=lambda i: -scores[i]):
        if scores[i] <= 0 or budget <= 0:
            break
        p = passages[i]
        if p.table in tables:
            continue
        text = p.text
        if p.table and len(p.table) <= max(budget, len(text)):
            text = p.table
            tables.add(p.table)
        if len(text) > budget and chosen:
            continue
        chosen.append((i, text))
        budget -= len(text)
    return chosen
