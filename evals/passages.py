#!/usr/bin/env python3
"""Does the choice of passages bring the answer? Compares, within the same limits, choosing by whole words only and as Miga chooses.
No search engine takes part. Two groups of questions:
  own      passages.json: questions that do not use the words of the page, or are in another language, on pages that are downloaded the first time
  miracl   questions of people and paragraphs of Wikipedia that somebody marked as right or wrong (CC BY-SA 4.0), in the languages of --langs

uv run --with pyarrow evals/passages.py --langs es,en,de"""
import argparse
import asyncio
import json
import math
import random
import re
import sys
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from itertools import islice
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from miga import passages
from miga.reader import QUERY_CHARS, SEARCH_CHARS, SEARCH_WEAK, Reader
from miga.search import Cache

HERE = Path(__file__).resolve().parent
KEPT = HERE / "runs" / "passages"
MIRACL = "https://huggingface.co/datasets/mteb/MIRACLReranking/resolve/main/{0}-{1}/dev-00000-of-00001.parquet"
WAYS = {"words": 0, "miga": passages.FRAGMENTS}


def own():
    """(set, question, pages, how much to send, a function that says if the answer arrived)"""
    groups, file = json.loads((HERE / "passages.json").read_text()), KEPT / "pages.json"
    if not file.exists():
        async def fetch():
            reader = Reader(Cache(":memory:", "pages", 3600))
            urls = [u for g in groups.values() for u in g["pages"]]
            got = await asyncio.gather(*(reader.page(u, archive=False) for u in urls), return_exceptions=True)
            await reader.close()
            for url, page in zip(urls, got):
                if isinstance(page, BaseException):
                    print("not read:", url, page, file=sys.stderr)
            return {u: (d["title"], d["content"]) for u, d in zip(urls, got) if not isinstance(d, BaseException)}
        file.write_text(json.dumps(asyncio.run(fetch()), ensure_ascii=False))
    kept = json.loads(file.read_text())
    for group in groups.values():
        pages = [kept[u] for u in group["pages"] if u in kept]
        for language, question, gold in group["questions"]:
            right = next((p for p in pages if any(re.search(gold, q.text, re.S) for q in passages.split(p[1], p[0]))), None)
            if right:
                def arrived(out, gold=gold):
                    return any(re.search(gold, text, re.S) for texts in out for text in texts)
                name = "own, " + ("same language" if language == group["language"] else "another language")
                yield name, question, pages, {"budget": SEARCH_CHARS, "weak": SEARCH_WEAK, "measure": passages.cost}, arrived
                yield name + ", one page", question, [right], {"budget": QUERY_CHARS, "start": True}, arrived


def miracl(language, n):
    import pyarrow.parquet as pq
    rows = {}
    for kind in ("queries", "qrels", "corpus"):
        file = KEPT / f"{language}-{kind}.parquet"
        if not file.exists():
            urllib.request.urlretrieve(MIRACL.format(language, kind), file)
        rows[kind] = pq.read_table(file).to_pylist()
    text, marks = {r["_id"]: r["text"] for r in rows["corpus"]}, {}
    for r in rows["qrels"]:
        marks.setdefault(r["query-id"], []).append((r["corpus-id"], r["score"] > 0))
    random.Random(7).shuffle(rows["queries"])
    for q in rows["queries"][:n]:
        docs = marks[q["_id"]]
        random.Random(q["_id"]).shuffle(docs)
        right = [i for i, (_, good) in enumerate(docs) if good]
        if right:
            yield f"miracl {language}", q["text"], [("", text[i]) for i, _ in docs], {"budget": 3000}, lambda out, right=right: any(out[i] for i in right)


def sign(a, b):
    """The chance of a difference like this, or larger, if both ways were equally good."""
    return min(1, 2 * sum(math.comb(a + b, k) for k in range(min(a, b) + 1)) / 2 ** (a + b))


def cases(source, n):
    return own() if source == "own" else miracl(source, n)


def compare(source, n, part, parts):
    out = []
    for name, question, pages, how, arrived in islice(cases(source, n), part, None, parts):
        row = []
        for passages.FRAGMENTS in WAYS.values():
            row.append(bool(arrived(passages.best(question, pages, **how))))
        out.append((name, row))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--langs", default="es,en")
    ap.add_argument("-n", type=int, default=200, help="questions of each language")
    ap.add_argument("--procs", type=int, default=4)
    a = ap.parse_args()
    KEPT.mkdir(parents=True, exist_ok=True)
    sources = ["own", *filter(None, a.langs.split(","))]
    for source in sources:
        next(cases(source, a.n))        # whatever has to be downloaded, once
    found = {}
    with ProcessPoolExecutor(a.procs) as pool:
        for rows in pool.map(compare, *zip(*((source, a.n, k, a.procs) for source in sources for k in range(a.procs)))):
            for name, row in rows:
                found.setdefault(name, []).append(row)
    found["all"] = [row for rows in found.values() for row in rows]
    print(f"{'answers that arrive':38}{'of':>5}" + "".join(f"{w:>9}" for w in WAYS) + "   only miga / only words")
    for name, rows in found.items():
        more, less = sum(r[1] > r[0] for r in rows), sum(r[1] < r[0] for r in rows)
        print(f"{name:38}{len(rows):>5}" + "".join(f"{sum(r[i] for r in rows):>9}" for i in range(len(WAYS))) + f"   {more} / {less}, p = {sign(more, less):.2g}")


if __name__ == "__main__":
    main()
