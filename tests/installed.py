"""Installs Miga as a person would, with the installer of this system, and uses it. For the machines of GitHub, or a folder to throw away:

  packaging/pack.sh http://127.0.0.1:18900 && python tests/installed.py [FOLDER] [--fake-engines]

It registers a real service, unless MIGA_AUTOSTART=0.
"""
import contextlib
import functools
import http.server
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOWS = sys.platform == "win32"
PORT = 18890
BEGAN = time.monotonic()


def say(text):
    print(f"[{time.monotonic() - BEGAN:6.1f} s] {text}", flush=True)


def check(what, right, seen=""):
    if not right:
        print(f"::error title={sys.platform}::{what} {str(seen)[:1500]}".replace("\n", "%0A"), flush=True)
        raise SystemExit(1)
    say(f"✓ {what}")


def get(path, data=None, timeout=90):
    body = json.dumps(data).encode() if data is not None else None
    try:
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", body, {"Content-Type": "application/json"}), timeout=timeout) as r:
            return r.read().decode()
    except urllib.error.HTTPError as e:
        return e.read().decode()        # it says what went wrong


def until(what, wait=60):
    end = time.monotonic() + wait
    while time.monotonic() < end:
        with contextlib.suppress(OSError, ValueError):
            if it := what():
                return it
        time.sleep(0.2)


def answers():
    return get("/", timeout=3).startswith("Miga is running")


def listener():
    """The process that answers at the port."""
    if WINDOWS:
        rows = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout.splitlines()
        return next((int(row.split()[-1]) for row in rows if f":{PORT} " in row and "LISTENING" in row), None)
    if sys.platform == "darwin":
        out = subprocess.run(["lsof", "-nP", "-t", f"-iTCP:{PORT}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
    else:
        out = subprocess.run(["ss", "-Hltnp", f"sport = :{PORT}"], capture_output=True, text=True).stdout.partition("pid=")[2].partition(",")[0]
    return int(out.split()[0]) if out.split() else None


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


class Engines(Quiet):
    """In the place of SearXNG: with it, what is tested does not depend on what the search engines think of this network."""

    def do_GET(self):
        sys.path.insert(0, str(ROOT))
        from miga.search import PACE
        body = json.dumps({"engines": [{"name": n, "enabled": True, "categories": ["general", "web"]} for n in PACE], "unresponsive_engines": [],
                           "results": [{"url": "https://example.com/a", "title": "python tutorial", "content": "python guide", "engines": ["brave"], "engine": "brave"}]})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode())


def install(env):
    how = (["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "Get-Content -Raw -LiteralPath $env:SCRIPT | iex; exit $LASTEXITCODE"] if WINDOWS
           else ["sh", ROOT / "dist/install.sh"])
    began = time.monotonic()
    r = subprocess.run(how, env={**env, "SCRIPT": str(ROOT / "dist/install.ps1")}, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=400)
    print(r.stdout, r.stderr, sep="", end="")
    check(f"the installer ends well, in {time.monotonic() - began:.0f} s", r.returncode == 0, r.stdout + r.stderr)


def main():
    folder = [a for a in sys.argv[1:] if not a.startswith("--")]
    home = Path(folder[0] if folder else tempfile.mkdtemp(prefix="Peña García ")) / ".miga"
    env = {**os.environ, "MIGA_HOME": str(home), "MIGA_PORT": str(PORT), "MIGA_RELEASE": "http://127.0.0.1:18900"}
    servers = {18900: functools.partial(Quiet, directory=ROOT / "dist")}
    if "--fake-engines" in sys.argv:
        servers[18901] = Engines
        env["MIGA_SEARXNG_URL"] = "http://127.0.0.1:18901"
    for port, handler in servers.items():
        threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", port), handler).serve_forever, daemon=True).start()
    miga = str(home / "bin" / ("miga.exe" if WINDOWS else "miga"))

    # Settings go where a person writes them: the service does not see the variables of this terminal.
    home.mkdir(parents=True, exist_ok=True)
    (home / ".env").write_text("".join(f"{k}={env.pop(k)}\n" for k in ("MIGA_PORT", "MIGA_SEARXNG_URL", "MIGA_AUTOSTART") if k in env), encoding="utf-8")
    install(env)
    try:
        check("it answers", answers())
        page = get("/read?url=https://example.com")
        check("it reads a page", "Example Domain" in page, page)
        say(f"a search brings {len(json.loads(get('/search?q=python&limit=5'))['results'])} results; the engines may refuse this network")

        first = listener()
        os.kill(first, signal.SIGTERM if WINDOWS else signal.SIGKILL)      # on Windows both are the same: it ends there and then
        log = home / "log/miga.log"
        check("killed, it comes back", until(lambda: answers() and listener() != first), log.read_text(errors="replace")[-1500:] if log.exists() else "")

        lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
                 {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
        asked = "".join(json.dumps(x) + "\n" for x in lines)

        def stdio():
            r = subprocess.run([miga, "stdio"], input=asked, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
            return {t["name"] for line in r.stdout.splitlines() for t in json.loads(line)["result"].get("tools", ())}, r
        tools, r = stdio()
        check("an agent sees its tools", tools >= {"web_search"}, r)
        subprocess.run([miga, "stop"], env=env, check=True)
        check("it stops", not until(answers, 2))
        tools, r = stdio()
        check("the first agent that needs it starts it", tools and answers(), r)

        install(env)        # the same again, as an update
        check("it answers after an update", answers())
        versions = [p.name for p in (home / "app").iterdir() if p.is_dir()]
        check("the version before it is gone", len(versions) == 1 or WINDOWS, versions)
    finally:
        subprocess.run([miga, "uninstall"], env=env, timeout=60)
        gone = until(lambda: not home.exists(), 30)
        check("uninstalled, nothing is left", gone, [str(p) for p in home.rglob("*")][:20] if home.exists() else "")
        check("nobody answers any more", not until(answers, 1))


if __name__ == "__main__":
    main()
