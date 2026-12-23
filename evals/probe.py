#!/usr/bin/env python3
"""Probe a SearXNG-style API: does it answer, how fast, and is the answer in the snippets?

No model involved. `hit` means the SimpleQA Verified answer appears, after normalising the text, in the title or
snippet of the first K results, not counting pages that publish the benchmark. It is a rough bound, good for
comparing configurations; the full harness gives the real number.

  python3 evals/probe.py --base URL --engines bing,mojeek   # each engine of a SearXNG on its own
  python3 evals/probe.py                                    # the running service, as a client sees it
"""
import argparse
import csv
import hashlib
import json
import random
import re
import statistics
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Same file, revision and digest as the harness's benchmarks/simpleqa_verified.
URL = ("https://huggingface.co/datasets/google/simpleqa-verified/resolve/"
       "0dc97e0d28d8233463e005cdc4475cc2a13ba2dc/simpleqa_verified.csv")
SHA = "b5db21155444763543fe31b67e7cf28ce2bb225742a5b889421c5f182e2f92f5"
DATA = Path(__file__).parent / ".datasets" / "simpleqa_verified.csv"


def questions(n, seed):
    if not DATA.exists():
        DATA.parent.mkdir(exist_ok=True)
        DATA.write_bytes(urllib.request.urlopen(URL, timeout=60).read())
    if hashlib.sha256(DATA.read_bytes()).hexdigest() != SHA:
        raise SystemExit(f"{DATA}: unexpected digest")
    with DATA.open(newline="", encoding="utf-8") as f:
        rows = [(r["problem"], r["answer"]) for r in csv.DictReader(f)]
    return random.Random(seed).sample(rows, n)


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"(?<=\d),(?=\d)", "", s)
    return " " + " ".join(re.findall(r"[a-z0-9.]*[a-z0-9]", s)) + " "


def contains(text, gold):
    gold = norm(re.sub(r"\(.*?\)", "", gold))   # drops "(acceptable range: ...)" and similar notes
    return bool(gold.strip()) and gold in norm(text)


LEAK_URL = re.compile(r"simple-?_?qa|sealqa|frames-?_?benchmark|browsecomp|artificialanalysis\.ai/microevals|"
                      r"huggingface\.co/datasets", re.I)


def opening(q):
    """The first 60% of a question, normalised: enough to recognise a copy."""
    words = norm(q).split()
    return " " + " ".join(words[:max(8, len(words) * 6 // 10)]) + " "


def is_leak(r, q):
    """A page that publishes the benchmark itself: its URL names it, or it repeats the question almost word for word."""
    return bool(LEAK_URL.search(r["url"])) or opening(q) in norm(f"{r.get('title')} {r.get('content')}")


def check_engines(base, wanted):
    """SearXNG does not complain about an engine that is missing or failed to load: it queries ALL of them instead."""
    with urllib.request.urlopen(f"{base}/config", timeout=10) as r:
        loaded = {e["name"] for e in json.load(r)["engines"]}
    if missing := [e for e in wanted if e and e not in loaded]:
        raise SystemExit(f"engines not loaded at {base}: {', '.join(missing)} (see docker logs)")


def search(base, q, engine):
    p = {"q": q, "format": "json", "language": "en"}
    if engine:
        p["engines"] = engine
    t = time.monotonic()
    try:
        with urllib.request.urlopen(f"{base}/search?{urllib.parse.urlencode(p)}", timeout=30) as r:
            d = json.load(r)
        results, failed = d["results"], d.get("unresponsive_engines", [])
    except Exception as e:
        results, failed = [], [["http", repr(e)[:80]]]
    return results, failed, time.monotonic() - t


def run(base, engine, qs, pause, k):
    answered, hits, leaks, lat, failures, served = 0, 0, 0, [], {}, {}
    for i, (q, gold) in enumerate(qs):
        if i:
            time.sleep(pause)
        results, failed, t = search(base, q, engine)
        lat.append(t)
        answered += bool(results)
        clean = [r for r in results if not is_leak(r, q)]
        leaks += len(results) - len(clean)
        hits += any(contains(f"{r.get('title')} {r.get('content')}", gold) for r in clean[:k])
        for name, reason in failed:
            key = f"{name}: {reason}"
            failures[key] = failures.get(key, 0) + 1
        for e in {e for r in results for e in r.get("engines", [])}:
            served[e] = served.get(e, 0) + 1
    return {"engine": engine or "(all)", "n": len(qs), "with_results": answered, "hits": hits, "leaks": leaks,
            "p50_s": round(statistics.median(lat), 2), "max_s": round(max(lat), 2), "served": served, "failures": failures}


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--base", default="http://127.0.0.1:8890")
    a.add_argument("--engines", default="", help="comma separated; empty = the full configuration")
    a.add_argument("-n", type=int, default=10)
    a.add_argument("-k", type=int, default=10, help="results taken into account")
    a.add_argument("--pause", type=float, default=3.0, help="seconds between queries to the same engine")
    a.add_argument("--seed", type=int, default=0)
    a.add_argument("--json", action="store_true")
    o = a.parse_args()
    engines = [e.strip() for e in o.engines.split(",") if e.strip()] or [""]
    if any(engines):
        check_engines(o.base, engines)
    qs = questions(o.n, o.seed)
    with ThreadPoolExecutor(len(engines)) as ex:
        rows = list(ex.map(lambda e: run(o.base, e, qs, o.pause, o.k), engines))
    rows.sort(key=lambda f: (-f["hits"], -f["with_results"]))
    if o.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return
    print(f"{'engine':22}{'results':>8}{'hits':>8}{'leaks':>6}{'p50':>7}{'max':>7}  failures")
    for f in rows:
        print(f"{f['engine']:22}{f['with_results']:>5}/{f['n']:<2}{f['hits']:>5}/{f['n']:<2}{f['leaks']:>6}"
              f"{f['p50_s']:>7}{f['max_s']:>7}  {f['failures'] or ''}")
        if f["engine"] == "(all)":
            print("  served by:", f["served"])


if __name__ == "__main__":
    main()
