#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["tiktoken==0.12.0"]
# ///
"""What each local search service costs: memory, processor, seconds and tokens. All of them called over MCP, as an agent would.

  evals/cost.py weight [ROUNDS] [NAME...]     memory and processor for the same 12 pages and 4 searches (3 rounds, about 25 minutes each)
  evals/cost.py search [N [FROM]]   asks both the same N questions (30, about 30 minutes), leaving out the first FROM: the first 60 were used on 26 December 2026
  evals/cost.py answer              a model answers with only what each search brought, and another one grades it. Which ones: evals/.env, as for compare.sh
  evals/cost.py score               the tables, from runs/cost/
  WAYS="miga|wigolo, at its best" evals/cost.py search 30      only these ways

Every round starts with nothing saved: the others in new containers, and Miga as it is installed, a service of the user, with the code and the packages of this copy.
wigolo has the models that its own setup installs. Needs Linux with systemd and cgroup v2, and 6 GB of memory to spare.
"""
import contextlib
import csv
import hashlib
import itertools
import json
import os
import random
import re
import shutil
import socket
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from math import comb
from pathlib import Path

from probe import DATA, LEAK_URL, contains, norm, opening
from probe import questions as verified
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
SEED, PAUSE = 20261226, 12
# The questions come from the first SimpleQA. All those of SimpleQA Verified, a thousand of them, were used at some point while writing Miga.
QUESTIONS = "https://openaipublic.blob.core.windows.net/simple-evals/simple_qa_test_set.csv"
SHA = "feee3f7e7db3617e94e8fcf1977b756ec420ef8568f4e0fcbbe0e92e9d5fc032"
USED = {313, 783, 2440, 2998, 3563, 3761, 4112}         # and these, in another study
I_DO_NOT_KNOW = "I don't know"
# wigolo's own image has no Chrome, its last resort when the engines turn it away: see rivals.sh, which builds this one.
WIGOLO = "eval-wigolo"
WAYS = {    # how each one is asked: two ways for each, so that the search engines see as much of one as of the other
    "miga": ("miga", "web_search", {}),
    "wigolo, at its best": ("wigolo", "search", {"search_depth": "deep", "read": 3, "force_refresh": True}),
    "miga, no pages": ("miga", "web_search", {"read_pages": False}),
    "wigolo, as it comes": ("wigolo", "search", {"force_refresh": True}),
}
WITH_PAGES = {"miga": ("web_search", {}), "wigolo": ("search", {"read": 3, "force_refresh": True})}      # to weigh them: at its best wigolo loads one more model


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
        args = [*t.args, "--security-opt", f"seccomp={seccomp()}", "-v", f"{models()}:/data"] if name == "wigolo" else t.args
        docker("run", "-d", "--name", f"cost-{name}", "-p", f"127.0.0.1:{t.port}:{t.mcp_port}", *args, WIGOLO if name == "wigolo" else t.image, *t.command)
        where = f"system.slice/docker-{docker('inspect', '-f', '{{.Id}}', f'cost-{name}')}.scope"
    for _ in range(150):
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


def models():
    """A new folder of data for wigolo with what `wigolo init` leaves in it. Its image has no models, and without them it is not what its authors recommend."""
    ready, new = OUT / "wigolo-ready", OUT / "wigolo"
    if not ready.exists():
        making = OUT / "wigolo-making"
        making.mkdir(exist_ok=True)
        docker("run", "--rm", "-v", f"{making}:/data", WIGOLO, "warmup", "--reranker", "--embeddings", "--plain")
        making.rename(ready)
    shutil.rmtree(new, ignore_errors=True)
    shutil.copytree(ready, new, symlinks=True)
    return new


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
        tool, more = WITH_PAGES[name]
        return ask(client, tool, {"query": query, **more})[:2]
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


def questions():
    """[(number, question, answer)] in the order in which they are used, without those that resemble one of SimpleQA Verified."""
    file = DATA.with_name("simple_qa_test_set.csv")
    if not file.exists():
        file.parent.mkdir(exist_ok=True)
        file.write_bytes(urllib.request.urlopen(QUESTIONS, timeout=60).read())
    if hashlib.sha256(file.read_bytes()).hexdigest() != SHA:
        sys.exit(f"{file}: unexpected digest")
    with file.open(newline="", encoding="utf-8") as f:
        every = [(i, r["problem"].strip(), r["answer"].strip()) for i, r in enumerate(csv.DictReader(f))]
    random.Random(SEED).shuffle(every)
    words = lambda s: set(re.findall(r"\w+", s.lower()))       # noqa: E731
    known = [words(q) for q, _ in verified(1000, 0)]
    for i, q, gold in every:
        w = words(q)
        if i not in USED and not any(len(w & k) >= .6 * min(len(w), len(k)) for k in known):
            yield i, q, gold


def online():
    for host in ("1.1.1.1", "8.8.8.8"):
        with contextlib.suppress(OSError):
            socket.create_connection((host, 443), 4).close()
            return True
    return False


def search(n, skip=0, ways=tuple(WAYS)):
    qs = list(itertools.islice(questions(), skip, skip + n))
    with ThreadPoolExecutor() as pool:
        clients = dict(zip(("miga", "wigolo"), (c for _, c in pool.map(start, ("miga", "wigolo")))))
    time.sleep(20)
    for q in ("opening hours of the Louvre", "how tall is Mount Fuji"):      # the first searches of each one open connections and browsers, and load models
        for name, tool, more in (WAYS[w] for w in ways):
            ask(clients[name], tool, {"query": q, **more})
            time.sleep(PAUSE)
    file = OUT / "search.json"
    done = [r for r in json.loads(file.read_text()) if r["question"] not in {i for i, *_ in qs}] if file.exists() else []
    draw = random.Random(f"{SEED} {skip}")
    for i, q, gold in qs:
        for way in draw.sample(ways, len(ways)):
            name, tool, more = WAYS[way]
            there = online()
            text, failed, took = ask(clients[name], tool, {"query": q, **more})
            done.append({"question": i, "way": way, "seconds": took, "failed": failed, "online": there and online(), "text": text, "q": q, "gold": gold})
            print(i, way, took, "FAILED" if failed else len(text), "" if done[-1]["online"] else "THIS COMPUTER HAD NO NETWORK", flush=True)
            time.sleep(PAUSE)
        file.write_text(json.dumps(done, ensure_ascii=False, indent=1))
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


def clean(way, text, q):
    """The reply without the pages that publish the questions: with the answer beside it, it would be an exam with the solutions. Yandex finds many."""
    leaks = lambda url, piece: bool(LEAK_URL.search(url) or opening(q) in norm(piece))      # noqa: E731
    if not way.startswith("wigolo"):
        for url, piece in pieces(way, text):
            if url and leaks(url[0], piece):
                text = text.replace(piece, "")
        return text
    if not any(url and leaks(url[0], piece) for url, piece in pieces(way, text)):
        return text
    d = json.loads(text)
    for k in ("results", "evidence", "citations"):
        d[k] = [x for x in d.get(k) or [] if not leaks(x.get("url") or "", json.dumps(x, ensure_ascii=False))]
    return json.dumps(d, indent=2, ensure_ascii=False)


def answer():
    """What an agent would do with each reply, and whether it is right. The model that grades is not told which tool it was, nor that there are several."""
    env = dict(line.split("#")[0].strip().split("=", 1) for line in (ROOT / "evals/.env").read_text().splitlines() if "=" in line.split("#")[0]) | os.environ
    model, url = env["MODEL"], env["MODEL_URL"]
    judge, judge_url = env.get("JUDGE", model), env.get("JUDGE_URL", url)
    grader = (Path(env.get("HARNESS_DIR", ROOT / "evals/.harness")) / "benchmarks/simpleqa_verified/grader_prompt.txt").read_text()

    def say(url, model, prompt, **more):
        body = json.dumps({"model": model, "temperature": 0, "messages": [{"role": "user", "content": prompt}], **more}).encode()
        for last in (False, False, True):
            try:
                with urllib.request.urlopen(urllib.request.Request(f"{url}/chat/completions", body, {"Content-Type": "application/json"}), timeout=180) as r:
                    return (json.load(r)["choices"][0]["message"]["content"] or "").strip()
            except OSError:
                if last:
                    raise

    def one(r):
        r["answer"] = said = say(url, model, f"Answer the question using only what the search returned. If it does not say it, answer exactly: {I_DO_NOT_KNOW}.\n"
                                 "Answer in one short sentence, with nothing else.\n\n"
                                 f"<search>\n{clean(r['way'], r['text'], r['q'])[:60000]}\n</search>\n\nQuestion: {r['q']}", max_tokens=200, chat_template_kwargs={"enable_thinking": False})
        letter = "C" if norm(said) == norm(I_DO_NOT_KNOW) else say(judge_url, judge, grader.format(question=r["q"], target=r["gold"], predicted_answer=said), max_tokens=3000)
        r["grade"] = {"A": "right", "B": "wrong", "C": "does not know"}.get(letter, "?")

    file = OUT / "search.json"
    rows = json.loads(file.read_text())
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(one, [r for r in rows if r.get("grade", "?") == "?"]))
    file.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    print("To read by hand, and write in search.json: the grades that are missing, and those that do not agree with the comparison letter by letter.")
    for r in sorted(rows, key=lambda r: r["answer"]):       # in an order that does not tell whose they are
        if r["grade"] == "?" or (r["grade"] == "right") != contains(r["answer"], r["gold"]):
            print(f"- {r['q']}\n    {r['grade']}: {r['answer']}\n    the answer: {r['gold']}")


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
    ways = [w for w in WAYS if any(w in d for d in by.values())]
    by = {i: d for i, d in by.items() if len(d) == len(ways) and all(r["online"] for r in d.values())}
    for d in by.values():
        for way, r in d.items():
            r["found"], r["right"] = not r["failed"] and contains(clean(way, r["text"], r["q"]), r["gold"]), r.get("grade") == "right"
    print(f"\n{len(by)} questions.\n\n| | Right | Wrong | \"{I_DO_NOT_KNOW}\" | Failed searches | Answer in the text | Seconds: median | 9 of 10 under | Tokens: median |\n|---" + "|---" * 8 + "|")
    for way in ways:
        got = [d[way] for d in by.values()]
        s = sorted(r["seconds"] for r in got)
        print(f"| {way} |", " | ".join(str(sum(r.get("grade") == g for r in got)) for g in ("right", "wrong", "does not know")),
              f"| {sum(r['failed'] for r in got)} | {sum(r['found'] for r in got)} | {statistics.median(s):.1f} | {s[int(0.9 * (len(s) - 1))]:.1f} | {statistics.median(r['tokens'] for r in got):,.0f} |")
    for a, b in itertools.combinations(ways, 2):
        for key, what in (("right", "were answered right"), ("found", "had the answer in the text")):
            only = [sum(d[x][key] and not d[y][key] for d in by.values()) for x, y in ((a, b), (b, a))]
            print(f"{a} against {b}: {only[0]} {what} only with the first, {only[1]} only with the second (p = {by_chance(*only):.2g})")
        both = [d for d in by.values() if not d[a]["failed"] and not d[b]["failed"]]
        print(f"    where neither failed, {len(both)}: {sum(d[a]['right'] for d in both)} and {sum(d[b]['right'] for d in both)} right")


if __name__ == "__main__":
    action, *more = sys.argv[1:] or [""]
    OUT.mkdir(parents=True, exist_ok=True)
    if action == "weight":
        weight(int(more[0]) if more else 3, more[1:] or tuple(TOOLS))
    elif action == "search":
        search(*map(int, more or [30]), ways=tuple(os.environ["WAYS"].split("|")) if "WAYS" in os.environ else tuple(WAYS))
    elif action == "answer":
        answer()
    elif action == "score":
        score()
    else:
        sys.exit(__doc__)
