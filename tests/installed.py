"""Installs Miga as a person would, with the installer of this system, and uses it. For the machines of GitHub, or a folder to throw away:

  packaging/pack.sh http://127.0.0.1:18900 && python tests/installed.py [FOLDER] [--fake-engines]

On the machines of GitHub it registers a real service.
"""
import atexit
import contextlib
import functools
import hashlib
import http.server
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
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


def processes(home):
    """Those that run from its folder. On Windows, with one of them the folder would still be there."""
    return [] if WINDOWS else [row for row in subprocess.run(["ps", "-A", "-ww", "-o", "pid=,args="], capture_output=True, text=True).stdout.splitlines() if f"{home}/" in row]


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


def install(env, *names, well=True):
    how = (["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "Get-Content -Raw -LiteralPath $env:SCRIPT | iex; exit $LASTEXITCODE"] if WINDOWS
           else ["sh", ROOT / "dist/install.sh", *names])
    began = time.monotonic()
    r = subprocess.run(how, env={**env, "SCRIPT": str(ROOT / "dist/install.ps1"), "MIGA_AGENTS": " ".join(names)}, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=400)
    print(r.stdout, r.stderr, sep="", end="")
    check(f"the installer ends {'well' if well else 'saying that it failed'}, in {time.monotonic() - began:.0f} s", (r.returncode == 0) == well, r.stdout + r.stderr)
    check("without warnings that are not ours", "Warning" not in r.stdout + r.stderr, r.stdout + r.stderr)


def memory():
    """A folder that is not on a disk, or None. Installing writes thousands of small files, and with a busy disk that was most of the wait. On the
    machines of GitHub it stays on the disk, as on anybody's computer."""
    folder = Path("/dev/shm")
    if (sys.platform == "linux" and not os.environ.get("GITHUB_ACTIONS") and os.access(folder, os.W_OK | os.X_OK)
            and shutil.disk_usage(folder).free > 4 << 30 and not os.statvfs(folder).f_flag & os.ST_NOEXEC):     # some do not let programs run from there
        return folder


def spoiled(folder):
    """A release whose service falls as it starts."""
    folder.mkdir(parents=True, exist_ok=True)
    wheel = next((ROOT / "dist").glob("*.whl"))
    with zipfile.ZipFile(wheel) as old, zipfile.ZipFile(folder / wheel.name, "w", zipfile.ZIP_DEFLATED) as new:
        for f in old.namelist():
            new.writestr(f, b"raise SystemExit('spoiled')" if f == "miga/server.py" else old.read(f))
    for f in ("install.sh", "install.ps1"):
        shutil.copy(ROOT / "dist" / f, folder)
    lines = (ROOT / "dist/requirements.txt").read_text().replace(hashlib.sha256(wheel.read_bytes()).hexdigest(), hashlib.sha256((folder / wheel.name).read_bytes()).hexdigest())
    (folder / "requirements.txt").write_text(lines.replace(":18900/", ":18902/"))
    return folder


def agents(env, miga, connected):
    """Programs that only have a folder with settings: enough to see what Miga writes in them."""
    files = [Path(env["HOME"]) / ".cursor/mcp.json", (Path(env["APPDATA"]) if WINDOWS else Path(env["HOME"]) / (
        "Library/Application Support" if sys.platform == "darwin" else ".config")) / "Claude/claude_desktop_config.json"]
    if connected is None:
        for f in files:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text('{\n  "mcpServers": {"other": {"command": "x"}}\n}\n')
        return
    entries = [json.loads(f.read_text(encoding="utf-8"))["mcpServers"] for f in files]
    if not connected:
        return check("the agents are as they were", all(e == {"other": {"command": "x"}} for e in entries), entries)
    command = entries[1]["miga"]
    check("the agents have it", entries[0]["miga"]["url"].endswith(f":{PORT}/mcp") and command["command"] == miga, entries)
    return [command["command"], *command["args"]]


def main():
    folder = [a for a in sys.argv[1:] if not a.startswith("--")]
    home = Path(folder[0] if folder else tempfile.mkdtemp(prefix="Peña García ", dir=memory())) / ".miga"
    if not folder:
        atexit.register(shutil.rmtree, home.parent, ignore_errors=True)     # also if something fails: it may be in memory
    if not os.environ.get("GITHUB_ACTIONS"):        # this computer is somebody's: nothing of theirs is seen, nor changed
        os.environ |= {"MIGA_AUTOSTART": "0", **{k: str(home.parent) for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA")}}
        for k in ("XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "GEMINI_CLI_HOME", "HERMES_HOME", "OPENCLAW_STATE_DIR"):
            os.environ.pop(k, None)
    env = {"HOME": str(Path.home()), **os.environ, "MIGA_HOME": str(home), "MIGA_PORT": str(PORT), "MIGA_RELEASE": "http://127.0.0.1:18900"}
    servers = {18902: functools.partial(Quiet, directory=spoiled(home.parent / "spoiled")), 18900: functools.partial(Quiet, directory=ROOT / "dist")}
    if "--fake-engines" in sys.argv:
        servers[18901] = Engines
        env["MIGA_SEARXNG_URL"] = "http://127.0.0.1:18901"
    for port, handler in servers.items():
        threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", port), handler).serve_forever, daemon=True).start()
    miga = str(home / "bin" / ("miga.exe" if WINDOWS else "miga"))

    # Settings go where a person writes them: the service does not see the variables of this terminal.
    home.mkdir(parents=True, exist_ok=True)
    (home / ".env").write_text("".join(f"{k}={env.pop(k)}\n" for k in ("MIGA_PORT", "MIGA_SEARXNG_URL", "MIGA_AUTOSTART") if k in env), encoding="utf-8")
    agents(env, miga, None)
    install(env, "cursor", "claude-desktop")
    try:
        check("it answers", answers())
        size = sum(f.stat().st_size for f in home.rglob("*") if f.is_file() and not f.is_symlink()) >> 20
        print(f"::notice title={sys.platform}::{size} MB on disk", flush=True)
        page = get("/read?url=https://example.com")
        check("it reads a page", "Example Domain" in page, page)
        print(f"::notice title={sys.platform}::what parses pages: {json.loads(get('/health')).get('parsers')}", flush=True)
        found = json.loads(get("/search?q=python&limit=5"))
        # The engines may refuse this network, but SearXNG has to be there to say so.
        check(f"it searches: {len(found.get('results', ()))} results", found.get("results") or "searxng:" not in str(found), found)

        log = home / "log/miga.log"
        said = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        check("nor does its log complain about that", "Proactor" not in said, said)

        first = listener()
        os.kill(first, signal.SIGTERM if WINDOWS else signal.SIGKILL)      # on Windows both are the same: it ends there and then
        check("killed, it comes back", until(lambda: answers() and listener() != first), log.read_text(errors="replace")[-1500:] if log.exists() else "")

        r = subprocess.run([miga, "browser", "on"], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        if "no Chrome, Edge or Brave" in r.stderr:
            print(f"::notice title={sys.platform}::no browser here to draw pages with", flush=True)
        else:
            check("it finds the browser of this computer and draws a page with it", r.returncode == 0 and answers(), r)
            page = get("/read?url=https://docsify.js.org/%23/quickstart")
            check("and so does the service", "could not be used" not in page and "without running JavaScript" not in page.split("In a browser")[0], page)
            print(f"::notice title={sys.platform}::{r.stdout.strip()[:110]}; {len(page)} characters of a page with JavaScript", flush=True)
            check("it is switched off again", subprocess.run([miga, "browser", "off"], env=env).returncode == 0 and "drawn with the browser" not in get("/"))

        lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
                 {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
        asked = "".join(json.dumps(x) + "\n" for x in lines)

        command = agents(env, miga, True)
        bare = {k: v for k, v in env.items() if not k.startswith("MIGA_")}      # an agent knows nothing about where Miga is

        def stdio():
            r = subprocess.run(command, input=asked, env=bare, capture_output=True, text=True, encoding="utf-8", timeout=120)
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
        install({**env, "MIGA_RELEASE": "http://127.0.0.1:18902"}, well=False)
        check("after an update that does not work, the one before is there", answers())
    finally:
        subprocess.run([miga, "uninstall"], env=env, timeout=60)
        gone = until(lambda: not home.exists(), 30)
        check("uninstalled, nothing is left", gone, [str(p) for p in home.rglob("*")][:20] if home.exists() else "")
        check("nor any process", until(lambda: not processes(home), 10), processes(home))
        check("nobody answers any more", not until(answers, 1))
        agents(env, miga, False)


if __name__ == "__main__":
    main()
