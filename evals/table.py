#!/usr/bin/env python3
"""Compare the variants of a compare.sh run:  python3 evals/table.py BENCHMARK TAG [BASE] [--markdown]

Correct answers with a 95% CI (Wilson), paired difference against BASE (exact two-sided McNemar), and how many searches
came back empty or failed according to the raw responses, which is what the agent actually saw.
"""
import gzip
import json
import math
import statistics
import sys
from pathlib import Path

ORDER = ["no-search", "searxng", "searxng-same", "wigolo", "ddgs", "search-stack", "search-stack-pages"]


def wilson(k, n, z=1.96):
    if not n:
        return 0, 0
    p, d = k / n, 1 + z * z / n
    m, r = (p + z * z / 2 / n) / d, z * math.sqrt(p * (1 - p) / n + z * z / 4 / n / n) / d
    return m - r, m + r


def mcnemar(a, b):
    n = a + b
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(a, b) + 1)) / 2**n) if n else 1.0


def raw(d):
    """(searches, empty, failed, latencies) as the search backend answered; retries count once."""
    n = empty = failed = 0
    lat = []
    for f in sorted((d / "raw").glob("*.jsonl.gz")):
        if f.name == "run.jsonl.gz":
            continue
        last = {}
        with gzip.open(f, "rt") as h:
            for x in map(json.loads, h):
                if "retriever" in x:
                    last[x["query"]] = x   # the last attempt wins
        for x in last.values():
            n += 1
            lat.append(x["latency_s"])
            if x.get("status") != 200:
                failed += 1
                continue
            b = x["body"] if isinstance(x["body"], list) else json.loads(x["body"])["results"]
            empty += not b
    return n, empty, failed, lat


def main():
    args = [a for a in sys.argv[1:] if a != "--markdown"]
    bench, tag, base = args[0], args[1], args[2] if len(args) > 2 else "search-stack"
    root = Path(__file__).resolve().parent.parent / "runs" / bench
    grades, rows = {}, {}
    for r in ORDER:
        d = root / f"{tag}-{r}"
        if not (d / "manifest.json").exists():
            continue
        tasks = [json.loads(f.read_text()) for f in d.glob("*.json") if f.name not in ("manifest.json", "summary.json")]
        grades[r] = {x["id"]: x["grade"] == "CORRECT" for x in tasks}
        n, e, f, lat = raw(d)
        rows[r] = [len(tasks), sum(grades[r].values()), sum(x["grade"] == "UNGRADED" for x in tasks),
                   sum(bool(x.get("forced_by")) for x in tasks), n, e, f, statistics.median(lat) if lat else 0,
                   *(statistics.median(v) if v else 0 for v in ([x["elapsed_s"] for x in tasks if x.get("elapsed_s")],
                                                                [x["usage"]["prompt_tokens"] for x in tasks if x.get("usage")]))]
    md = "--markdown" in sys.argv
    head = ["variant", "correct", "95% CI", "ungraded", "forced", "searches", "empty", "failed", "p50 search",
            "p50 question", "p50 tokens in", f"vs {base}"]
    out = []
    for r, (n, ok, bad, forced, b, e, f, p50, q50, tok) in rows.items():
        lo, hi = wilson(ok, n)
        common = grades[r].keys() & grades.get(base, {}).keys()
        won = sum(grades[r][i] and not grades[base][i] for i in common)
        lost = sum(grades[base][i] and not grades[r][i] for i in common)
        pair = "" if r == base or not common else f"+{won} −{lost}, p={mcnemar(won, lost):.3f}"
        out.append([r, f"{ok}/{n}", f"{lo:.0%}–{hi:.0%}", bad, forced, b, f"{e / b if b else 0:.0%}",
                    f"{f / b if b else 0:.0%}", f"{p50:.1f} s", f"{q50:.0f} s", f"{tok / 1000:.0f}k", pair])
    if md:
        print("| " + " | ".join(head) + " |\n|" + "---|" * len(head))
        for x in out:
            print("| " + " | ".join(map(str, x)) + " |")
        return
    w = [max(len(str(x[i])) for x in [head, *out]) for i in range(len(head))]
    for x in [head, *out]:
        print("  ".join(str(c).ljust(w[0]) if i == 0 else str(c).rjust(w[i]) for i, c in enumerate(x)))


if __name__ == "__main__":
    main()
