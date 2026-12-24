#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["tiktoken==0.12.0"]
# ///
"""What each local search service costs: memory, processor, seconds and tokens. All of them called over MCP, as an agent would.

  evals/cost.py weight [ROUNDS] [NAME...]     memory and processor for the same 12 pages and 4 searches (3 rounds, about 25 minutes each)
  evals/cost.py search [N]          seconds, tokens and answers found for the same N questions (40, about 40 minutes)
  evals/cost.py score               the tables, from runs/cost/
  WAYS="miga|wigolo, read: 3" evals/cost.py search 0,5,9       only these ways, and the questions with these numbers

Every round starts with nothing saved: the others in new containers, and Miga as it is installed, a service of the user, with the code and the packages of this copy.
Needs Linux with systemd and cgroup v2, and 6 GB of memory to spare.
"""
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from math import comb
from pathlib import Path

from probe import LEAK_URL, contains, norm, opening, questions
from trust import TOOLS, Mcp, docker

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "runs" / "cost"
MIGA, UNIT = OUT / "miga", "cost-miga"
PAGES = """https://docs.python.org/3/library/asyncio-task.html https://en.wikipedia.org/wiki/Bread https://www.sqlite.org/lang_select.html
https://www.postgresql.org/docs/current/sql-select.html https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Status
https://www.rfc-editor.org/rfc/rfc9110.html https://www.gnu.org/software/bash/manual/bash.html https://peps.python.org/pep-0008/
https://go.dev/ref/spec https://www.nist.gov/pml/owm/metric-si/si-units https://bitcoin.org/bitcoin.pdf
https://www.kernel.org/doc/html/latest/admin-guide/cgroup-v2.html""".split()
SEARCHES = ["how does sourdough starter ferment", "sqlite wal mode checkpoint starvation", "height of the tallest dam in Mexico", "http 425 too early meaning",
            "why do cats purr", "postgres vacuum full vs vacuum", "who designed the Sydney Opera House", "python asyncio taskgroup cancel",
            "how long do lithium batteries last in storage", "nginx 499 status code", "population of Iceland", "css container queries support"]
SEED, PAUSE = 2312, 12
# wigolo's own image has no Chrome, its last resort when the engines turn it away: see rivals.sh, which builds this one.
WIGOLO = "eval-wigolo"
WAYS = {    # how each one is asked: with the text of the pages, and only for links and snippets
    "miga": ("miga", "web_search", {}),
    "wigolo, read: 3": ("wigolo", "search", {"read": 3, "force_refresh": True}),
    "miga, snippets": ("miga", "web_search", {"read_pages": False}),
    "wigolo, snippets": ("wigolo", "search", {"force_refresh": True}),
}


def start(name, wait=True):
    """A new one. Returns the folder where the system writes down what it uses, and a client."""
    t = TOOLS[name]
    stop(name)
    if name == "miga":
        shutil.rmtree(MIGA / "data", ignore_errors=True)
        settings = {"MIGA_HOME": MIGA, "MIGA_PORT": t.port, "MIGA_CACHE_HOURS": 0}
        subprocess.run(["systemd-run", "--user", "--quiet", "--collect", f"--unit={UNIT}", *(f"--setenv={k}={v}" for k, v in settings.items()),
                        ROOT / ".venv/bin/python", "-I", "-m", "miga", "serve"], check=True)
        where = subprocess.run(["systemctl", "--user", "show", "-P", "ControlGroup", UNIT], capture_output=True, text=True, check=True).stdout.strip()
    else:
        args = [*t.args, "--security-opt", f"seccomp={seccomp()}"] if name == "wigolo" else t.args
        docker("run", "-d", "--name", f"cost-{name}", "-p", f"127.0.0.1:{t.port}:{t.mcp_port}", *args, WIGOLO if name == "wigolo" else t.image, *t.command)
        where = f"system.slice/docker-{docker('inspect', '-f', '{{.Id}}', f'cost-{name}')}.scope"
    for _ in range(90):
        try:
            return Path("/sys/fs/cgroup", where.lstrip("/")), Mcp(f"http://127.0.0.1:{t.port}/mcp")
        except OSError:
            time.sleep(1)
    sys.exit(f"{name} did not start")


def stop(name):
    if name == "miga":
        subprocess.run(["systemctl", "--user", "stop", UNIT], capture_output=True)
    else:
        docker("rm", "-fv", f"cost-{name}", check=False)


def seccomp():
    f = OUT / "seccomp.json"
    if not f.exists():
        subprocess.run(["curl", "-fsS", "https://raw.githubusercontent.com/microsoft/playwright/v1.56.1/utils/docker/seccomp_profile.json", "-o", f], check=True)
    return f


class Meter:
    """Memory as `docker stats` counts it (without the disk cache that can be let go) and processor time."""

    def __init__(self, folder):
        self.folder, self.top, self.on = folder, 0, True
        threading.Thread(target=self.watch, daemon=True).start()

    def memory(self):
        stat = dict(line.split() for line in (self.folder / "memory.stat").read_text().splitlines())
        return (int((self.folder / "memory.current").read_text()) - int(stat["inactive_file"])) / 1e6

    def cpu(self):
        return int((self.folder / "cpu.stat").read_text().split()[1]) / 1e6

    def watch(self):
        while self.on:
            self.top = max(self.top, self.memory())
            time.sleep(0.1)

    def during(self, work):
        """(what it returned, processor seconds, highest memory, seconds)"""
        cpu, began, self.top = self.cpu(), time.time(), 0
        got = work()
        took = time.time() - began
        time.sleep(3)       # what it leaves running in the background is also its cost
        return got, round(self.cpu() - cpu, 1), round(self.top), round(took, 1)


def ask(client, tool, arguments):
    """(text, whether it failed, seconds)"""
    began = time.time()
    try:
        text, failed = client.call(tool, arguments)
    except Exception as e:
        text, failed = f"{type(e).__name__}: {e}", True
    return text, failed, round(time.time() - began, 2)


def look_up(name, client, query):
    """One search with the text of the pages. TinySearch does it in two calls, and the agent makes both."""
    if name != "tinysearch":
        return ask(client, *{n: (tool, {"query": query, **more}) for n, tool, more in list(WAYS.values())[:2]}[name])[:2]
    text, failed, _ = ask(client, "search", {"items": [{"query": query}]})
    urls = list(dict.fromkeys(re.findall(r'https?://[^\s"<>)\]]+', text)))[:3]
    return ask(client, "scrape_urls", {"items": [{"url": u, "query": query} for u in urls]})[:2] if urls else (text, True)


def weight(rounds, names=tuple(TOOLS)):
    turn = threading.Lock()     # one search at a time: they share the connection that the engines see

    def one(name, k):
        folder, client = start(name)
        m = Meter(folder)
        time.sleep(60)
        row = {"tool": name, "round": k, "started": round(m.memory())}
        read = m.during(lambda: [ask(client, *TOOLS[name].call(u)) for u in PAGES])

        def search():
            found = []
            for q in SEARCHES[4 * k % len(SEARCHES):][:4]:
                with turn:
                    text, failed = look_up(name, client, q)
                    found.append(not failed and len(text) > 500)
                    time.sleep(3)
            return found
        searched = m.during(search)
        row |= {"pages": sum(len(text) > 500 and not failed for text, failed, _ in read[0]), "pages_cpu": read[1], "pages_top": read[2], "pages_s": read[3],
                "searches": sum(searched[0]), "searches_cpu": searched[1], "searches_top": searched[2]}
        time.sleep(57)
        row["after_1m"] = round(m.memory())
        time.sleep(240)
        row["after_5m"] = round(m.memory())
        cpu = m.cpu()
        time.sleep(480)     # Miga is mostly asleep, and what is left are checks 80 s apart: a shorter look would count one too many or too few
        row["idle_cpu_percent"] = round((m.cpu() - cpu) / 480 * 100, 2)
        time.sleep(240)     # some close what they no longer use, but not before a quarter of an hour
        row["after_17m"] = round(m.memory())
        m.on = False
        time.sleep(0.3)
        stop(name)
        print(json.dumps(row), flush=True)
        return row

    file = OUT / "weight.json"
    rows = [r for r in json.loads(file.read_text()) if r["tool"] not in names] if file.exists() else []
    for k in range(rounds):
        with ThreadPoolExecutor() as pool:
            rows += pool.map(lambda n: one(n, k), names)
        file.write_text(json.dumps(rows, indent=1))


def search(n, rows=None, ways=tuple(WAYS)):
    """`rows`: the numbers of the questions, to leave out those used while writing the code."""
    every = questions(1000, SEED)
    qs = [(i, *every[i]) for i in (rows or range(n))]
    with ThreadPoolExecutor() as pool:
        clients = dict(zip(("miga", "wigolo"), (c for _, c in pool.map(start, ("miga", "wigolo")))))
    time.sleep(20)
    for name, tool, more in (WAYS[w] for w in ways):      # the first search of each one opens connections and browsers
        ask(clients[name], tool, {"query": "opening hours of the Louvre", **more})
        time.sleep(PAUSE)
    draw, done = random.Random(SEED), []
    for i, q, gold in qs:
        for way in draw.sample(ways, len(ways)):
            name, tool, more = WAYS[way]
            text, failed, took = ask(clients[name], tool, {"query": q, **more})
            done.append({"question": i, "way": way, "seconds": took, "failed": failed, "text": text, "q": q, "gold": gold})
            print(i, way, took, "FAILED" if failed else len(text), flush=True)
            time.sleep(PAUSE)
        (OUT / "search.json").write_text(json.dumps(done, ensure_ascii=False, indent=1))
    for name in clients:
        stop(name)


def by_chance(a, b):
    """Two-sided sign test."""
    n, k = a + b, min(a, b)
    return min(1, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1


def pieces(way, text):
    """[(address, text)] of what a reply says about the web."""
    if not way.startswith("wigolo"):
        return [(re.search(r"https?://\S+", p), p) for p in re.split(r"\n(?=\d+\. )", text)]
    try:
        d = json.loads(text)
    except ValueError:
        return []
    return [(re.search(r"https?://\S+", x.get("url") or ""), json.dumps(x, ensure_ascii=False)) for k in ("results", "evidence", "citations") for x in d.get(k) or []]


def answered(replies):
    """Which ways brought the answer. The pages that publish the benchmark, or repeat the question, are left out for all of them."""
    parts = {way: [] if r["failed"] else [(url[0] if url else "", p) for url, p in pieces(way, r["text"])] for way, r in replies.items()}
    any_reply = next(iter(replies.values()))
    leaks = {url for ps in parts.values() for url, p in ps if LEAK_URL.search(p) or opening(any_reply["q"]) in norm(p)}
    return {way: contains("\n".join(p for url, p in ps if url not in leaks), any_reply["gold"]) for way, ps in parts.items()}


def score():
    import tiktoken
    spread = lambda v, d=0: f"{statistics.median(v):,.{d}f}" + (f" ({min(v):,.{d}f}–{max(v):,.{d}f})" if max(v) - min(v) >= 10 ** -d else "")
    if (f := OUT / "weight.json").exists():
        rows = json.loads(f.read_text())
        print("Median of the rounds (lowest–highest). Memory in MB, processor in seconds.\n\n| |", " | ".join(TOOLS), "|\n|---|" + "---|" * len(TOOLS))
        for key, label in {"started": "Memory just started", "pages_top": "Highest, reading", "searches_top": "Highest, searching", "after_1m": "1 minute after", "after_5m": "5 minutes after", "after_17m": "17 minutes after",
                           "pages_cpu": "Processor, 12 pages", "searches_cpu": "Processor, 4 searches", "idle_cpu_percent": "Processor at rest, % of a core", "pages": "Pages read, of 12",
                           "searches": "Searches with text, of 4"}.items():
            print(f"| {label} |", " | ".join(spread(got, 2 if key == "idle_cpu_percent" else 0) if (got := [r[key] for r in rows if r["tool"] == t and key in r]) else "not measured" for t in TOOLS), "|")
    if not (f := OUT / "search.json").exists():
        return
    count, by = tiktoken.get_encoding("o200k_base"), {}
    for r in json.loads(f.read_text()):
        by.setdefault(r["question"], {})[r["way"]] = r | {"tokens": len(count.encode(r["text"], disallowed_special=()))}
    for replies in by.values():
        for way, found in answered(replies).items():
            replies[way]["found"] = found
    ways = [w for w in WAYS if any(w in d for d in by.values())]
    by = {i: d for i, d in by.items() if len(d) == len(ways)}
    print(f"\n{len(by)} questions.\n\n| | Seconds: median | 9 of 10 under | Tokens: median | Answer in the text | Failed |\n|---|---|---|---|---|---|")
    for way in ways:
        got = [d[way] for d in by.values()]
        s = sorted(r["seconds"] for r in got)
        print(f"| {way} | {statistics.median(s):.2f} | {s[int(0.9 * (len(s) - 1))]:.2f} | {statistics.median(r['tokens'] for r in got):,.0f} | "
              f"{sum(r['found'] for r in got)} | {sum(r['failed'] for r in got)} |")
    for a, b in (("miga", "wigolo, read: 3"), ("miga, snippets", "wigolo, snippets"), ("miga", "wigolo, snippets")):
        if a not in ways or b not in ways:
            continue
        for key in ("seconds", "tokens"):
            less, more = (sum((d[a][key] - d[b][key]) * way < 0 for d in by.values()) for way in (1, -1))
            print(f"{a} against {b}: fewer {key} in {less}, more in {more} (p = {by_chance(less, more):.2g})")
        only = [sum(d[x]["found"] and not d[y]["found"] for d in by.values()) for x, y in ((a, b), (b, a))]
        print(f"{a} against {b}: only the first found {only[0]}, only the second {only[1]} (p = {by_chance(*only):.2g})")


if __name__ == "__main__":
    action, *more = sys.argv[1:] or [""]
    OUT.mkdir(parents=True, exist_ok=True)
    if action == "weight":
        weight(int(more[0]) if more else 3, more[1:] or tuple(TOOLS))
    elif action == "search":
        search(int(more[0]) if more and "," not in more[0] else 40, [int(x) for x in more[0].split(",")] if more and "," in more[0] else None,
               tuple(os.environ["WAYS"].split("|")) if "WAYS" in os.environ else tuple(WAYS))
    elif action == "score":
        score()
    else:
        sys.exit(__doc__)
