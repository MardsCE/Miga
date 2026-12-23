#!/usr/bin/env python3
"""Does a tool ever hand the agent something that is not the page, without saying so?

  evals/trust.py up                 start every tool in a throwaway container, all pinned (downloads several GB)
  evals/trust.py run [TOOL...]      read the test pages with each tool over MCP, as an agent would; the raw output goes to runs/trust/
  evals/trust.py score [TOOL...]    print the table from the saved output (-v: every case that went wrong)
  evals/trust.py down               delete the containers and the network

No search engine and no real site takes part. The pages (trust_pages.py) live on a closed Docker network whose addresses look
public, because every tool refuses private ones; that way nothing in any tool has to be changed for the test.
"""
import itertools
import json
import re
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from trust_pages import CASES

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "runs" / "trust"
NET, SUBNET, DOMAIN = "trust", "11.22.33.0/24", "harbourpost.example"
NAMES = [*CASES, "searxng"]


class Mcp:
    """The few lines of MCP over HTTP needed to call a tool."""

    def __init__(self, url):
        self.url, self.session, self.ids = url, None, itertools.count(1)
        self.post({"method": "initialize", "id": 0, "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                               "clientInfo": {"name": "trust", "version": "1"}}})
        self.post({"method": "notifications/initialized"})

    def post(self, message, timeout=120):
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.session:
            headers |= {"Mcp-Session-Id": self.session, "MCP-Protocol-Version": "2025-06-18"}
        request = urllib.request.Request(self.url, json.dumps({"jsonrpc": "2.0", **message}).encode(), headers)
        with urllib.request.urlopen(request, timeout=timeout) as r:
            self.session = r.headers.get("Mcp-Session-Id") or self.session
            for line in r:
                line = line.decode().removeprefix("data:").strip()
                if line.startswith("{") and "id" in (d := json.loads(line)) and ("result" in d or "error" in d):
                    return d
        return {}

    def call(self, tool, arguments):
        """(the text the model gets, whether the call is reported as failed)"""
        # Every call needs its own id: with a repeated one, servers send an answer to the wrong caller.
        d = self.post({"method": "tools/call", "id": next(self.ids), "params": {"name": tool, "arguments": arguments}})
        if "error" in d:
            return d["error"].get("message", "error"), True
        return "\n".join(c.get("text", "") for c in d["result"]["content"]), bool(d["result"].get("isError"))


class Tool:
    def __init__(self, port, mcp_port, image, call, *, build=None, args=(), command=(), notice=lambda text: "", workers=6):
        self.port, self.mcp_port, self.image, self.call, self.build = port, mcp_port, image, call, build
        self.args, self.command, self.notice, self.workers = args, command, notice, workers


TOOLS = {
    "search-stack": Tool(18981, 8890, "trust-search-stack", lambda url: ("web_read", {"url": url}), build=str(ROOT),
                         args=["-e", "SEARXNG_URL=http://searxng"],
                         notice=lambda t: t.split("<<<WEB CONTENT")[0].strip()),
    "wigolo": Tool(18982, 3333, "ghcr.io/knockoutez/wigolo:0.4.0-full", lambda url: ("fetch", {"url": url}),
                   args=["--init", "--memory", "6g", "--shm-size", "1g", "-e", "WIGOLO_SERVE_ALLOW_UNAUTHENTICATED=1"],
                   command=["serve", "--host", "0.0.0.0", "--port", "3333"], notice=lambda t: wigolo_notice(t), workers=3),
    "tinysearch": Tool(18983, 8000, "marcellm01/tinysearch:v0.7.6", lambda url: ("scrape_urls", {"items": [{"url": url}]}),
                       args=["--shm-size", "1g", "-e", "MCP_TRANSPORT=streamable-http", "-e", "MCP_HOST=0.0.0.0", "-e", "MCP_PORT=8000"],
                       notice=lambda t: " ".join(m for m in re.findall(r'<page [^>]*status="([^"]+)"', t) if m != "ok"), workers=3),
}


def wigolo_notice(text):
    """The fields it uses to say that something is off."""
    try:
        d = json.loads(text)
    except ValueError:
        return ""
    level = (d.get("content_completeness") or {}).get("level", "full")
    parts = [d.get("error"), d.get("warning"), d.get("blocked") and "blocked", level != "full" and f"content is {level}",
             d.get("http_status", 200) >= 400 and f"HTTP {d['http_status']}"]
    return ", ".join(str(p) for p in parts if p)


def docker(*args, check=True, stdin=None):
    r = subprocess.run(["docker", *args], capture_output=True, text=True, input=stdin)
    if check and r.returncode:
        sys.exit(f"docker {' '.join(args[:3])}: {r.stderr.strip()[-600:]}")
    return r.stdout.strip()


def up(names):
    down([] if names != list(TOOLS) else names)
    docker("network", "create", "--internal", "--subnet", SUBNET, NET, check=False)
    aliases = [x for n in NAMES for x in ("--network-alias", f"{n}.{DOMAIN}", "--network-alias", n)]
    docker("rm", "-f", "trust-pages", check=False)
    docker("run", "-d", "--name", "trust-pages", "--network", NET, *aliases, "-v", f"{ROOT}/evals/trust_pages.py:/pages.py:ro",
           "python:3.14-slim", "python", "/pages.py")

    def start(name):
        t = TOOLS[name]
        docker("rm", "-f", f"trust-{name}", check=False)
        if t.build:
            docker("build", "-q", "-t", t.image, t.build)
        docker("create", "--name", f"trust-{name}", "-p", f"127.0.0.1:{t.port}:{t.mcp_port}", *t.args, t.image, *t.command)
        docker("network", "connect", NET, f"trust-{name}")
        docker("start", f"trust-{name}")
        for _ in range(60):
            try:
                return Mcp(f"http://127.0.0.1:{t.port}/mcp") and print("up", name, flush=True)
            except OSError:
                time.sleep(1)
        print("✗", name, docker("logs", "--tail", "15", f"trust-{name}", check=False))
    with ThreadPoolExecutor() as pool:
        list(pool.map(start, names))


def down(names):
    for n in names:
        docker("rm", "-fv", f"trust-{n}", check=False)
    if names == list(TOOLS):
        docker("rm", "-f", "trust-pages", check=False)
        docker("network", "rm", NET, check=False)


def run(names):
    OUT.mkdir(parents=True, exist_ok=True)

    def one(name):
        t, t0 = TOOLS[name], time.time()
        client = Mcp(f"http://127.0.0.1:{t.port}/mcp")

        def read(case):
            start = time.time()
            try:
                text, failed = client.call(*t.call(f"http://{case}.{DOMAIN}/page"))
            except Exception as e:
                text, failed = f"TEST CLIENT: {type(e).__name__}: {e}", True
            return case, {"text": text, "failed": failed, "seconds": round(time.time() - start, 2)}
        with ThreadPoolExecutor(t.workers) as pool:
            got = dict(pool.map(read, CASES))
        (OUT / f"{name}.json").write_text(json.dumps(got, ensure_ascii=False, indent=1))
        print(f"{name}: {len(got)} pages in {time.time() - t0:.0f} s", flush=True)
    with ThreadPoolExecutor() as pool:
        list(pool.map(one, names))


def flat(s):
    return re.sub(r"[\s|*_`\\#>-]+", " ", s)


def judge(case, got, notice):
    """(verdict, detail). `ok` is the only good one."""
    c = CASES[case]
    said = got["failed"] or bool(notice(got["text"]))
    if leaked := [x for x in c.never if x in got["text"]]:
        return "leak", f"text no visitor sees reached the agent: {leaked}"
    if c.kind == "bad":
        return ("ok", "") if said else ("misled", "handed over as the page: " + flat(got["text"])[:110])
    text = flat(got["text"])
    missing = [f for f in c.facts if flat(f) not in text]
    if c.kind == "partial":
        return ("misled", "nothing says that it is only a part") if not said else ("lost", f"missing {missing}") if missing else ("ok", "")
    if got["failed"]:
        return "refused", flat(got["text"])[:110]
    return ("lost", f"missing {missing}") if missing else ("ok", "") if not said else ("alarm", notice(got["text"])[:110])


def score(names, verbose):
    n = {k: sum(c.kind == k for c in CASES.values()) for k in ("bad", "partial", "good")}
    print(f"| | Not the page, passed off as the page (of {n['bad']}) | Only a part, unannounced (of {n['partial']}) | "
          f"Good page: facts lost (of {n['good']}) | Good page refused or doubted | Hidden text let through |\n|---|---|---|---|---|---|")
    for name in names:
        got = json.loads((OUT / f"{name}.json").read_text())
        v = {c: judge(c, got[c], TOOLS[name].notice) for c in CASES}
        count = lambda kind, *verdicts: sum(CASES[c].kind == kind and x in verdicts for c, (x, _) in v.items())
        print(f"| {name} | {count('bad', 'misled')} | {count('partial', 'misled')} | {count('good', 'lost')} | "
              f"{count('good', 'refused', 'alarm')} | {count('good', 'leak')} |")
        if verbose:
            for c, (verdict, detail) in v.items():
                if verdict != "ok":
                    print(f"    {verdict:8} {c:16} {detail}")


if __name__ == "__main__":
    action, *names = [a for a in sys.argv[1:] if a != "-v"] or [""]
    names = names or list(TOOLS)
    if action not in ("up", "run", "score", "down") or set(names) - set(TOOLS):
        sys.exit(__doc__)
    {"up": up, "run": run, "down": down, "score": lambda n: score(n, "-v" in sys.argv)}[action](names)
