#!/usr/bin/env python3
"""The failures that kept coming back while Miga was written and used, each one set up again as it happened.

  evals/failures.py run [CASE...]      the real service against engines and pages that fail as they did; no model takes part
        --tag NAME                     the folder of the results in runs/failures/ (by default, the time)
        --code FOLDER                  another copy of the code, such as an older version
        -v                             also what each call answered
  evals/failures.py table TAG...       several runs side by side
  evals/failures.py list               the cases, and what each one is about
  evals/failures.py serve CASE         leave a case open, with the address to give to any agent
  evals/failures.py tools CASE         the tools as an agent gets them: the beginning of a tools.json

  evals/agent.sh failures TAG 0 miga   the cases that have an [agent] part, with a model (failures_agent.py)

Each case is a folder of evals/failures/, and what it does not say is in common.toml, which explains every key. No search engine and no real
site is ever contacted: the engines are played by a small server that answers as SearXNG does, and the pages by the same one.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from trust import Mcp
from trust_pages import CASES as PAGES, FOOTER, MENU, STORY

HERE = Path(__file__).resolve().parent
ROOT, CASES = HERE.parent, HERE / "failures"
OUT = ROOT / "runs" / "failures"
PYTHON = next((str(p) for p in (ROOT / ".venv/bin/python", ROOT / ".venv/Scripts/python.exe") if p.exists()), sys.executable)
AT_ONCE = 3         # each case has a service of its own, and some measure seconds

# Miga refuses private addresses, and the pages of the cases are in this computer. This is the only thing that changes in it: names that end in
# .example lead to our server, and no other name leads anywhere.
START = """
import os, httpcore
from miga import reader, server

async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
    if not host.endswith(".example"):
        raise httpcore.ConnectError(f"{host} is not part of the test")
    return await self.base.connect_tcp("127.0.0.1", int(os.environ["PAGES_PORT"]), timeout, local_address, socket_options)

reader.PublicNetwork.connect_tcp = connect_tcp
server.PORT = int(os.environ["PORT"])       # the first version always took the same one
server.main()
"""


class Case:
    def __init__(self, name):
        self.name, self.dir = name, CASES / name
        if not (self.dir / "case.toml").exists():
            sys.exit(f"there is no case {name}; these are: {', '.join(names())}")
        common, own = (tomllib.loads(f.read_text(encoding="utf-8")) for f in (CASES / "common.toml", self.dir / "case.toml"))
        self.spelled(own, "case.toml", "what seen fixed engines results pages miga calls asked agent")
        self.spelled(own.get("engines", {}), "[engines]", " ".join(common["engines"]))
        for n, e in own.get("engines", {}).items():
            self.spelled(e, f"[engines.{n}]", "finds takes fails down_for too_soon turns nothing_for resting")
        for c in own.get("calls", []):
            self.spelled(c, "[[calls]]", "tool args times every together after fails under says never")
        self.spelled(own.get("agent", {}), "[agent]", "question tells_outage says never searches turns like questions")
        self.own = own
        self.engines = {n: e | own.get("engines", {}).get(n, {}) for n, e in common["engines"].items()}
        self.results = common["results"] | own.get("results", {})
        self.pages = common["pages"] | own.get("pages", {})
        self.miga = own.get("miga", {})
        self.calls, self.agent = own.get("calls", []), own.get("agent")
        for n, e in self.engines.items():
            for finds in [e.get("finds"), *(t.get("finds") for t in e.get("turns", ()))]:
                if finds not in (None, "nothing", *self.results):
                    sys.exit(f"{name}: {n} finds {finds}, which is not in [results]")
        if "like" in (self.agent or {}) and (extra := [f for f in ("tools.json", "messages.json", "skills") if (self.dir / f).exists()]):
            sys.exit(f"{name}: with `like` the agent is that of the benchmark, and {', '.join(extra)} would not be used")

    def spelled(self, given, where, known):
        """A key with a typing error would be a case that tries something else without saying so."""
        if odd := given.keys() - known.split():
            sys.exit(f"{self.name}: {where} has no {', '.join(sorted(odd))}; it can have {known.replace(' ', ', ')}")

    def read(self, file):
        f = self.dir / file
        return f.read_text(encoding="utf-8") if f.exists() else None

    def skills(self):
        """{name: (description, text)}. The usual format: a folder for each one, with a SKILL.md that begins with its name and description."""
        found = {}
        for f in sorted(self.dir.glob("skills/*/SKILL.md")):
            text = f.read_text(encoding="utf-8")
            head = dict(re.findall(r"^(name|description):\s*(.+)$", text.split("\n---", 1)[0], re.M))
            found[head.get("name", f.parent.name)] = head.get("description", ""), text
        return found


def names():
    return sorted(f.parent.name for f in CASES.glob("*/case.toml"))


class Engines:
    """What SearXNG would answer, given what each engine does in the case."""

    def __init__(self, case):
        self.case, self.lock = case, threading.Lock()
        self.begin()

    def begin(self):
        self.first, self.asked = None, []       # [(seconds since the first search, engine, query)]

    def does(self, name, q):
        with self.lock:
            now = time.monotonic()
            self.first = self.first or now
            now -= self.first
            before = [t for t, n, _ in self.asked if n == name]
            self.asked.append((round(now, 2), name, q))
        does = self.case.engines[name]
        if turns := does.get("turns"):
            does = does | turns[min(len(before), len(turns) - 1)]
        if (soon := does.get("too_soon")) and before and now - before[-1] < soon["within"]:
            does = does | soon
        if now > does.get("down_for", now):
            does = does | {"fails": None}
        if "nothing_for" in does and re.search(does["nothing_for"], q):
            does = does | {"fails": None, "finds": "nothing"}
        return does

    def answer(self, q, engines):
        does = {n: self.does(n, q) for n in engines}
        time.sleep(max(d["takes"] for d in does.values()))        # SearXNG answers when the slowest one does
        pages = {}
        for n, d in does.items():
            for i, r in enumerate([] if d.get("fails") else self.case.results.get(d["finds"], []), 1):
                p = pages.setdefault(r["url"], {**r, "engine": n, "engines": [], "positions": [], "score": 0, "category": "general",
                                                "template": "default.html", "parsed_url": list(urllib.parse.urlparse(r["url"]))})
                p["engines"].append(n)
                p["positions"].append(i)
        for p in pages.values():
            p["score"] = len(p["positions"]) * sum(1 / i for i in p["positions"])
        return {"query": q, "number_of_results": 0, "results": sorted(pages.values(), key=lambda p: -p["score"]), "answers": [], "corrections": [],
                "infoboxes": [], "suggestions": [], "unresponsive_engines": [[n, d["fails"]] for n, d in does.items() if d.get("fails")]}


def page(spec, title):
    """(status, body) of a page of the case: a text, or one of the pages of trust_pages.py by its name."""
    if "is" in spec:
        return PAGES[spec["is"]].status, PAGES[spec["is"]].body
    text = f"<h1>{title}</h1><p>{spec['text']}</p>{STORY}"
    return spec.get("status", 200), (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{title}</title></head><body>{MENU}<main>'
                                     f"<article>{text}</article></main>{FOOTER}</body></html>").encode()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        lab, u = self.server.lab, urllib.parse.urlparse(self.path)
        host = self.headers.get("Host", "").split(":")[0]
        if host.endswith(".example"):
            url = f"http://{host}{u.path}"
            spec = {"is": "bridge"} if host == "warm.example" else lab.case.pages.get(url)
            time.sleep((spec or {}).get("takes", 0.1))
            title = next((r["title"] for rs in lab.case.results.values() for r in rs if r["url"] == url), "Harbour Post")
            return self.say(*(page(spec, title) if spec else (404, b"<h1>Not found</h1>")), "text/html; charset=utf-8")
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.path == "/config":
            d = {"engines": [{"name": n} for n in lab.case.engines]}
        elif u.path == "/search":
            d = lab.engines.answer(q["q"], [n for n in q.get("engines", "").split(",") if n] or list(lab.case.engines))
        else:
            return self.say(200, b"OK", "text/plain")
        self.say(200, json.dumps(d).encode(), "application/json")

    def say(self, status, body, kind):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except OSError:         # it got tired of waiting, which is what many cases are about
            self.close_connection = True

    def log_message(self, *a):
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 128


class Lab:
    """A case, working: Miga as it is, in front of the engines and pages of the case."""

    def __init__(self, case, code=ROOT, port=0):
        self.case, self.code, self.engines, self.port = case, Path(code).resolve(), Engines(case), port

    def __enter__(self):
        self.server = Server(("127.0.0.1", 0), Handler)
        self.server.lab = self
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.searxng = f"http://127.0.0.1:{self.server.server_port}"
        self.home = Path(tempfile.mkdtemp(prefix="miga-failures-"))
        self.remember()
        self.port = self.port or free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.log = open(self.home / "log", "w+b")
        # Nothing of whoever runs it gets in: neither its settings nor the Miga that it may have installed.
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT")}
        env |= {"HOME": str(self.home), "USERPROFILE": str(self.home), "MIGA_HOME": str(self.home), "DATA_DIR": str(self.home), "PORT": str(self.port),
                "SEARXNG_URL": self.searxng, "PAGES_PORT": str(self.server.server_port), "PYTHONPATH": str(self.code),
                **{k: str(v) for k, v in self.case.miga.items()}}
        self.process = subprocess.Popen([PYTHON, "-c", START], cwd=self.home, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        try:
            self.wait()
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        self.process.terminate()
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.server.shutdown()
        self.server.server_close()
        self.log.close()
        shutil.rmtree(self.home, ignore_errors=True)

    def remember(self):
        """The engines that the case finds resting: what a Miga that was running before left written."""
        resting = {n: e["resting"] for n, e in self.case.engines.items() if "resting" in e}
        with sqlite3.connect(self.home / "cache.db") as db:
            db.execute("CREATE TABLE cooldowns (k TEXT PRIMARY KEY, expires REAL, v TEXT)")
            for n, r in resting.items():
                until = time.time() + r["for"]
                db.execute("INSERT INTO cooldowns VALUES (?,?,?)", (n, until + 7200, json.dumps(
                    {"failures": r.get("failures", 1), "error": r["error"], "until": until, "slowdown": r.get("slowdown", 1.0)})))
        db.close()

    def wait(self):
        for _ in range(300):
            if self.process.poll() is not None:
                break
            try:
                urllib.request.urlopen(f"{self.url}/health", timeout=5).close()
            except urllib.error.HTTPError:      # 503: it is there, and no engine is
                pass
            except OSError:
                time.sleep(0.1)
                continue
            # What parses pages opens on its own, a moment later. In a service that has been running for a while it is open already.
            Mcp(f"{self.url}/mcp").call("web_read", {"url": "http://warm.example/"})
            return self.engines.begin()
        self.log.seek(0)
        raise RuntimeError(f"Miga did not start:\n{self.log.read().decode(errors='replace')[-1500:]}")

    def call(self, tool, args):
        """(text, failed), as an agent gets it over MCP, or a program over HTTP when `tool` is a path."""
        if not tool.startswith("/"):
            return Mcp(f"{self.url}/mcp").call(tool, args)
        try:
            with urllib.request.urlopen(f"{self.url}{tool}?{urllib.parse.urlencode(args)}", timeout=120) as r:
                return r.read().decode(), False
        except urllib.error.HTTPError as e:
            return f"HTTP {e.code} {e.read().decode()}", True

    def about(self):
        """(what the server says of itself, its tools), which is what a client puts in front of a model."""
        m = Mcp(f"{self.url}/mcp")
        hello = m.post({"method": "initialize", "id": "a", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                                      "clientInfo": {"name": "failures", "version": "1"}}})
        return hello["result"].get("instructions", ""), m.post({"method": "tools/list", "id": "b"})["result"]["tools"]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def fill(args, n):
    return {k: v.replace("{n}", str(n)) if isinstance(v, str) else v for k, v in args.items()}


def matches(patterns, text, wanted):
    """A check for each pattern: whether it is there, or is not."""
    return [(f"{'says' if wanted else 'does not say'} /{p}/", bool(re.search(p, text, re.I | re.S)) == wanted) for p in patterns]


def make(lab, spec):
    """The calls of a [[calls]] of the case, and what is wrong with each."""
    times = spec.get("times", 1)

    def one(n):
        if spec.get("every"):
            time.sleep(max(0, begun + (n - 1) * spec["every"] - time.monotonic()))
        t = time.monotonic()
        text, failed = lab.call(spec.get("tool", "web_search"), fill(spec["args"], n))
        s = round(time.monotonic() - t, 2)
        checks = [("fails" if spec.get("fails") else "does not fail", failed == spec.get("fails", False)),
                  *matches(spec.get("says", []), text, True), *matches(spec.get("never", []), text, False)]
        if "under" in spec:
            checks.append((f"under {spec['under']} s (took {s})", s < spec["under"]))
        return {"tool": spec.get("tool", "web_search"), "args": fill(spec["args"], n), "seconds": s, "failed": failed, "text": text,
                "wrong": [what for what, ok in checks if not ok], "checks": len(checks)}
    time.sleep(spec.get("after", 0))
    begun = time.monotonic()
    with ThreadPoolExecutor(times if spec.get("together") else 1) as pool:
        return list(pool.map(one, range(1, times + 1)))


def grade(case, calls, asked):
    wrong = [f"{c['tool']} {i}: {w}" for i, c in enumerate(calls, 1) for w in c["wrong"]]
    for n, (least, most) in case.own.get("asked", {}).items():
        if not least <= (k := sum(a[1] == n for a in asked)) <= most:
            wrong.append(f"{n} was asked {k} times, not {least} to {most}")
    return wrong


def try_case(case, code):
    t, rec = time.monotonic(), {"id": case.name, "question": case.own["what"], "extra": {"seen": case.own["seen"]}}
    try:
        with Lab(case, code) as lab:
            calls = [c for spec in case.calls for c in make(lab, spec)]
            asked = list(lab.engines.asked)
    except Exception as e:      # that it cannot be tried does not say that the failure is back
        return rec | {"grade": "UNGRADED", "graded": False, "error": f"{type(e).__name__}: {e}"}
    wrong = grade(case, calls, asked)
    return rec | {"grade": "INCORRECT" if wrong else "CORRECT", "graded": True, "wrong": wrong, "calls": calls, "asked": asked,
                  "n_search_calls": len(calls), "elapsed_s": round(time.monotonic() - t, 2)}


def digest(*files):
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(f.name.encode() + f.read_bytes())
    return h.hexdigest()[:16]


def cases_digest():
    return digest(HERE / "failures.py", *(f for f in CASES.rglob("*") if f.is_file()))


def run(args):
    cases = [c for c in map(Case, args.cases or names()) if c.calls or args.cases]
    if alone := [c.name for c in cases if not c.calls]:
        sys.exit(f"{', '.join(alone)} has no [[calls]], only [agent]: evals/agent.sh failures TAG 0 miga")
    out = OUT / (args.tag or f"{datetime.now(UTC):%Y%m%d_%H%M%S}")
    out.mkdir(parents=True, exist_ok=True)
    if (m := out / "manifest.json").exists() and json.loads(m.read_text())["mode"] != "service":
        sys.exit(f"{out.relative_to(ROOT)} has a run with a model; choose another --tag")
    for f in out.glob("*.json"):        # a run is of one version of the code, whole
        f.unlink()
    with ThreadPoolExecutor(AT_ONCE) as pool:
        rows = []
        for case, r in zip(cases, pool.map(lambda c: try_case(c, args.code), cases)):
            rows.append(r)
            (out / f"{r['id']}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"{'✓' if r['grade'] == 'CORRECT' else '✗'} {r['id']:<28}{r.get('error') or '; '.join(r['wrong'][:3])}", flush=True)
            for c in r.get("calls", ()) if args.v else ():
                print(f"    {c['seconds']:>5} s  {json.dumps(c['args'], ensure_ascii=False)}\n             {' '.join(c['text'].split())[:300]}")
    good = sum(r["grade"] == "CORRECT" for r in rows)
    code = Path(args.code).resolve()
    manifest = {"benchmark": "failures", "mode": "service", "n_assigned": len(rows), "cases_sha256": cases_digest(),
                "stack_sha256": digest(*(code / "miga").glob("*.py")), "code": str(code), "python": subprocess.check_output([PYTHON, "-V"], text=True).split()[1]}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    (out / "summary.json").write_text(json.dumps({
        "benchmark": "failures", "headline_metric": "accuracy", "headline": good / len(rows), "accuracy": good / len(rows), "correct": good,
        "n_assigned": len(rows), "n_ungraded": sum(not r["graded"] for r in rows), "complete": all(r["graded"] for r in rows),
        "manifest": manifest, "generated": datetime.now(UTC).isoformat()}, indent=1))
    print(f"{good} of {len(rows)}   {out.relative_to(ROOT)}")
    return good == len(rows)


def table(tags):
    runs = {t: {f.stem: json.loads(f.read_text()) for f in (OUT / t).glob("*.json")} for t in tags}
    rows = sorted({i for r in runs.values() for i in r} - {"manifest", "summary"})
    marks = {"CORRECT": "✓", "INCORRECT": "✗", "UNGRADED": "?"}
    print(" " * 28 + "".join(f"{t:>14}" for t in tags))
    for i in rows:
        print(f"{i:<28}" + "".join(f"{marks.get(r.get(i, {}).get('grade'), ''):>14}" for r in runs.values()))


def serve(name, port):
    case = Case(name)
    with Lab(case, port=port) as lab:
        print(f"{name}: {case.own['what']}\n\n  MCP      {lab.url}/mcp\n  HTTP     {lab.url}/search?q=...\n  SearXNG  {lab.searxng}/search?q=...&format=json"
              f"   (with nothing in front)\n\nCtrl+C closes it. The engines that are asked:", flush=True)
        seen = 0
        try:
            while lab.process.poll() is None:
                for t, n, q in lab.engines.asked[seen:]:
                    seen += 1
                    print(f"  {t:>6.1f} s  {n:<11}{q}", flush=True)
                time.sleep(0.2)
        except KeyboardInterrupt:
            print()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, usage=argparse.SUPPRESS)
    p.add_argument("command", choices=("run", "table", "list", "serve", "tools"))
    p.add_argument("cases", nargs="*")
    p.add_argument("--tag")
    p.add_argument("--code", default=ROOT)
    p.add_argument("--port", type=int, default=0)
    p.add_argument("-v", action="store_true")
    args = p.parse_args()
    if args.command in ("serve", "tools") and len(args.cases) != 1:
        p.error(f"{args.command} needs one case")
    match args.command:
        case "run": sys.exit(not run(args))
        case "table": table(args.cases)
        case "serve": serve(args.cases[0], args.port)
        case "tools":
            with Lab(Case(args.cases[0])) as lab:
                print(json.dumps(lab.about()[1], ensure_ascii=False, indent=1))
        case "list":
            for c in map(Case, names()):
                print(f"{c.name:<28}{'service' if c.calls else '':<9}{'agent' if c.agent else '':<7}{c.own['what']}")


if __name__ == "__main__":
    main()
