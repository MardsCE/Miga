"""Connects Miga to the agents of this machine, and disconnects it leaving them as they were.

  miga agents                 which ones are here, and which are connected
  miga connect NAME...        or: miga connect all
  miga disconnect NAME...     or: miga disconnect all

Each program is asked to change its own settings when it knows how to. When it does not, its file is changed here, and only our entry in it.
"""
import contextlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import Callable, NamedTuple

from . import jsonc
from . import home
from .home import HOME

URL = "http://127.0.0.1:8890"
DOCS = "https://github.com/MardsCE/miga/blob/HEAD/docs/connect.md"
PLUGINS = Path(__file__).parent / "plugins"
SYSTEM = platform.system()
TIMEOUT = 300       # seconds; installing a plugin in OpenClaw takes some of them, and Hermes may download things


class Failed(Exception):
    """Why an agent could not be connected or disconnected, for people."""


# ── Where each program keeps its things ──
def _folder(variable, *default):
    """The folder in that variable, or the usual one."""
    return Path(os.environ.get(variable) or Path.home().joinpath(*default))


def _settings(name):
    """Where a desktop program keeps its settings."""
    if SYSTEM == "Windows":
        return _folder("APPDATA", "AppData", "Roaming") / name
    if SYSTEM == "Darwin":
        return Path.home() / "Library" / "Application Support" / name
    return _folder("XDG_CONFIG_HOME", ".config") / name


def _claude_json():
    return [_folder("CLAUDE_CONFIG_DIR") / ".claude.json"]


def _claude_desktop():
    name = "claude_desktop_config.json"
    usual = _settings("Claude") / name
    if SYSTEM != "Windows":
        return [usual]
    # The version of the Microsoft Store has a folder of its own, and it has changed. In the older one, a file that is missing is looked for in the
    # usual place: creating it there would hide the servers that the person already has.
    local = _folder("LOCALAPPDATA", "AppData", "Local")
    older = [f / name for f in sorted(local.glob("Packages/*Claude_*/LocalCache/Roaming/Claude"))]
    return [*(f / name for f in sorted(local.glob("Claude-Data/*laude_*"))),
            *(f for f in older if f.exists() or not usual.exists()), usual]


def _opencode():
    folder = _folder("XDG_CONFIG_HOME", ".config") / "opencode"
    return [folder / f for f in ("opencode.json", "opencode.jsonc", "config.json")]


def _hermes():
    if SYSTEM == "Windows" and not os.environ.get("HERMES_HOME"):
        return _folder("LOCALAPPDATA", "AppData", "Local") / "hermes"
    return _folder("HERMES_HOME", ".hermes")


def _miga():
    """The command that starts this same Miga, by its full path: a program opened from the Dock or the Start menu does not have the PATH of a terminal."""
    name = "miga.exe" if SYSTEM == "Windows" else "miga"
    if Path(sys.prefix).parent == home.APP and (home.BIN / name).is_file():         # the one that stays when Miga is updated
        return [str(home.BIN / name)]
    for f in (Path(sys.argv[0]).absolute().parent / name, Path(sys.executable).parent / name):
        if f.is_file():
            return [str(f)]
    return [sys.executable, "-m", "miga"]


def _stdio(url):
    command, *args = [*_miga(), "stdio", *([] if url == home.address() else [url + "/mcp"])]
    return {"command": command, "args": args}


# ── The agents ──
class Mcp(NamedTuple):
    """An agent that takes an MCP server."""
    files: Callable                     # where its settings can be, the preferred one first
    at: tuple                           # the keys under which its servers can be
    entry: Callable | None = None       # what goes there, when we write it
    add: str = ""                       # or the command of its own that does it
    remove: str = ""


AGENTS = {
    "claude": Mcp(_claude_json, (("mcpServers",),), add="mcp add --scope user --transport http miga {}", remove="mcp remove --scope user miga"),
    "claude-desktop": Mcp(_claude_desktop, (("mcpServers",),), _stdio),       # it only starts commands
    "codex": Mcp(lambda: [_folder("CODEX_HOME", ".codex") / "config.toml"], (("mcp_servers",),), add="mcp add miga --url {}", remove="mcp remove miga"),
    "opencode": Mcp(_opencode, (("mcp", "servers"), ("mcp",)), add="mcp add --global miga --url {}"),       # version 2, and version 1
    "gemini": Mcp(lambda: [_folder("GEMINI_CLI_HOME") / ".gemini" / "settings.json"], (("mcpServers",),),
                  add="mcp add --scope user --transport http miga {}", remove="mcp remove --scope user miga"),
    "cursor": Mcp(lambda: [Path.home() / ".cursor" / "mcp.json"], (("mcpServers",),), lambda url: {"url": url + "/mcp"}),
    "vscode": Mcp(lambda: [_settings("Code") / "User" / "mcp.json"], (("servers",),), lambda url: {"type": "http", "url": url + "/mcp"}),
    "hermes": None,         # these two get a plugin of ours
    "openclaw": None,
}
# Where our plugin goes, and the settings it needs: the setting, the file that remembers what it had, and what it gets.
FOLDERS = {"hermes": lambda: _hermes() / "plugins" / "miga", "openclaw": lambda: _folder("OPENCLAW_STATE_DIR", ".openclaw") / "extensions" / "miga"}
SETTINGS = {
    "hermes": (("web.search_backend", "hermes.web.search_backend", "miga"),
               ("web.extract_backend", "hermes.web.extract_backend", "miga"),
               # Otherwise Hermes sends whatever fails here (the query, or the address of the page) to hosted services.
               ("web.keyless_rescue", "hermes.web.keyless_rescue", "false")),
    "openclaw": (("tools.web.search.provider", "openclaw.search", "miga"),
                 # web_fetch downloads every page by itself, whatever is installed. With both, the agent would keep using it.
                 ("tools.web.fetch.enabled", "openclaw.fetch", "false")),
}


# ── Running their commands ──
SHARED = ["/opt/homebrew/bin", "/usr/local/bin"]


def _path():
    """The PATH, and where these programs are usually installed: a new one may not be in it yet, and an agent opened from the Dock has almost nothing in it."""
    usual = [Path.home() / ".local/bin", Path.home() / ".opencode/bin"]
    usual += [_folder("APPDATA", "AppData", "Roaming") / "npm", _hermes() / "bin"] if SYSTEM == "Windows" else SHARED
    return os.pathsep.join(filter(None, [os.environ.get("PATH"), *map(str, usual)]))


def _find(name):
    places = _path().split(os.pathsep)
    if SYSTEM == "Windows" and name == "claude":        # the `claude` that is there opens Claude Desktop
        places = [p for p in places if "windowsapps" not in p.lower()]
    return shutil.which(name, path=os.pathsep.join(places))


def _line(command):
    """What subprocess needs to start a program. On Windows, what npm installs are .cmd files, which cmd.exe runs, and it does not understand the quotes
    that subprocess writes. So here everything goes between quotes, and with /s it takes away only the outer pair."""
    if not command[0].lower().endswith((".cmd", ".bat")):
        return command
    if any(c in word for word in command for c in '"\r\n'):
        raise Failed(f"cannot pass this to {command[0]}: {command[1:]}")
    words = " ".join(f'"{word}"' for word in command)
    return f'{os.environ.get("COMSPEC", "cmd.exe")} /d /s /c "{words}"'


def _program(name):
    """A function that runs that program and returns what it prints, or fails with what it says."""
    where = _find(name)
    if not where:
        raise Failed("its command is not on this machine")

    def run(*args):
        what = f"{name} {' '.join(map(str, args[:2]))}"
        try:
            # From the home folder: some of them would also look at the settings of the project they are started in.
            p = subprocess.run(_line([where, *map(str, args)]), stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
                               env={**os.environ, "PATH": _path()}, cwd=Path.home(), timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            raise Failed(f"`{what}` did not finish in {TIMEOUT} s") from None
        if p.returncode:
            raise Failed(f"`{what}` says: {p.stderr.strip() or p.stdout.strip() or f'error {p.returncode}'}")
        return p.stdout
    return run


# ── Files that belong to somebody else ──
def _read(file):
    """What the settings in a file say, or {} without it."""
    try:
        text = file.read_text(encoding="utf-8-sig")
        return tomllib.loads(text) if file.suffix == ".toml" else jsonc.loads(text)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise Failed(f"cannot read {file}: {e}") from None


def _has(data, path):
    for key in path:
        if not isinstance(data, dict) or key not in data:
            return False
        data = data[key]
    return True


def _replace(file, new, like=None):
    """Puts the new content in one step, so that nobody finds half a file."""
    temporary = file.with_name(file.name + ".miga-new")
    try:
        with open(temporary, "wb") as f:
            if like:
                shutil.copymode(like, temporary)        # before the content: there may be keys in it
            f.write(new)
            f.flush()
            os.fsync(f.fileno())
        for wait in (.1, .3, 1, 0):
            try:
                return os.replace(temporary, file)
            except PermissionError:
                if not wait or SYSTEM != "Windows":
                    raise
                time.sleep(wait)        # there, an antivirus or the program itself may have it open for a moment
    finally:
        temporary.unlink(missing_ok=True)


def _edit(file, change, by_hand):
    """Passes the text of a file through `change`. The first time, a copy of the file stays next to it."""
    try:
        real = file.resolve() if file.is_symlink() else file        # some people have here a link to the folder where they keep all their settings
        old = real.read_bytes() if real.exists() else b""
        new = change(old.decode()).encode()
        if new == old:
            return
        if real.exists() and not os.access(real, os.W_OK):
            raise PermissionError("it is read-only")
        real.parent.mkdir(parents=True, exist_ok=True)
        copy = file.with_name(file.name + ".before-miga")
        if old and not copy.exists():
            _replace(copy, old, like=real)
        if real.exists() and real.read_bytes() != old:
            raise ValueError("another program is changing it right now")
        _replace(real, new, like=real if old else None)
    except (OSError, ValueError) as e:
        raise Failed(f"{file} was left as it is ({e}). By hand: {by_hand}") from None


# ── Agents that take an MCP server ──
def _entries(agent):
    """Where our entry is: [(file, path)]."""
    return [(f, (*at, "miga")) for f in agent.files() for at in agent.at if _has(_read(f), (*at, "miga"))]


def _connect_mcp(name, url):
    agent = AGENTS[name]
    if agent.entry:
        value, path = agent.entry(url), (*agent.at[0], "miga")
        first, *others = agent.files()
        for f in [first, *(f for f in others if f.exists())]:
            _edit(f, lambda text: jsonc.put(text, path, value), f'inside "{path[0]}", add "miga": {json.dumps(value, ensure_ascii=False)}')
        return
    run, add = _program(name), agent.add.format(url + "/mcp").split()
    if name == "claude" and _entries(agent):        # it does not replace an entry that is already there
        run(*agent.remove.split())
    if name == "opencode" and "--global" not in run("mcp", "add", "--help"):        # version 1 has no such option: it is what it does
        add.remove("--global")
    run(*add)
    if not _entries(agent):
        raise Failed(f"it said yes, but miga is not in {' nor '.join(str(f) for f in agent.files() if f.exists()) or agent.files()[0]}")


def _disconnect_mcp(name):
    agent = AGENTS[name]
    if agent.remove and _entries(agent):
        _program(name)(*agent.remove.split())
    elif not agent.remove:
        for f, path in _entries(agent):
            before = _read(f.with_name(f.name + ".before-miga"))
            sections = [path[:i] for i in range(1, len(path))]
            _edit(f, lambda text: jsonc.drop(text, path, [s for s in sections if _has(before, s)]), f'delete "miga" from "{path[-2]}"')
    if left := _entries(agent):
        raise Failed(f"miga is still in {left[0][0]}")


# ── Agents with a plugin of ours ──
def _memories(file):
    """Where what a setting had may be written: here, or in the copy of the repository from which install.sh was run."""
    return [f / ".previous" / file for f in (HOME, PLUGINS.parent.parent, Path())]


def _remembered(file):
    return next((f.read_text(encoding="utf-8") for f in _memories(file) if f.is_file()), None)


def _shown(run, key):
    """What `config get` prints, or "" if the setting is not there. If that cannot be known, it fails: taking it for nothing would lose what the person had."""
    try:
        return run("config", "get", key)
    except Failed as e:
        if re.search(rf"(not found|not set|unset)\W+{re.escape(key)}", str(e)):
            return ""
        raise


def _get(run, key):
    text = _shown(run, key).strip()
    values = [x.strip() for x in text.splitlines() if re.fullmatch(r"\s*[\w.-]+\s*", x)]       # they may print notices too
    if text and not values:
        raise Failed(f"cannot understand what {key} has: {text[:200]}")
    return values[-1] if values else ""


def _remember(name, run):
    """Writes down what each setting has, before touching any, so that `disconnect` can put it back.

    One after another, although it is slow: OpenClaw locks its database even to read, and the second one at once fails."""
    again = FOLDERS[name]().exists()
    for key, file, ours, value in [(*s, _get(run, s[0])) for s in SETTINGS[name]]:
        # What is not ours is theirs. What looks like ours is theirs only if Miga was not here yet.
        if value.lower() != ours or (not again and _remembered(file) is None):
            (HOME / ".previous").mkdir(parents=True, exist_ok=True)
            _replace(HOME / ".previous" / file, value.encode())


def _put_back(name, run):
    for key, file, ours in SETTINGS[name]:
        if _get(run, key).lower() != ours:
            continue            # it was changed since, and not by us
        old = _remembered(file)
        if old is None and ours != "miga":
            _say(f"! {key} stays off: what it had before Miga is not written here. If you installed Miga from a copy of the repository, that copy "
                 f"knows: run this again from its folder. To turn it on yourself: {name} config unset {key}")
            continue
        if old and old != "miga":
            try:
                run("config", "set", key, old)
                continue
            except Failed as e:         # OpenClaw refuses a search provider that is not installed any more
                _say(f"! {key} had {old}, and {name} does not take it back, so now it has nothing: {str(e)[:300]}")
        run("config", "unset", key)


def _forget(name):
    for _, file, _ in SETTINGS[name]:
        for f in _memories(file):
            f.unlink(missing_ok=True)


def _copy_plugin(name, folder):
    shutil.copytree(PLUGINS / name, folder, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))


def _connect_hermes(url):
    run, folder = _program("hermes"), FOLDERS["hermes"]()
    _remember("hermes", run)
    again = folder.exists()
    _copy_plugin("hermes", folder)
    try:
        run("plugins", "enable", "miga", "--no-allow-tool-override")
    except Failed:
        if not again:
            shutil.rmtree(folder)
        raise
    for key, _, ours in SETTINGS["hermes"]:
        run("config", "set", key, ours)
    if url != URL:
        _say(f"! Set MIGA_URL={url} in Hermes' environment.")
    return "web_search and web_extract"


def _disconnect_hermes():
    run = _program("hermes")
    _put_back("hermes", run)
    with contextlib.suppress(Failed):
        run("plugins", "disable", "miga")
    shutil.rmtree(FOLDERS["hermes"](), ignore_errors=True)


SLOW = "  openclaw takes several seconds for each change, and there are a few..."


def _connect_openclaw(url):
    run, copy = _program("openclaw"), HOME / ".plugins" / "openclaw"
    _say(SLOW)
    _remember("openclaw", run)
    known = run("plugins", "install", "--help")
    options = [o for o in ("--force", "--accept-capabilities") if re.search(rf"(?<!\S){o}\b", known)]
    if "--force" not in options and FOLDERS["openclaw"]().exists():
        _uninstall(run)         # old versions refuse to install it over itself
    # From a copy that stays in the same place: some versions write down where it came from, and the package's folder changes with every update.
    shutil.rmtree(copy, ignore_errors=True)
    _copy_plugin("openclaw", copy)
    run("plugins", "install", copy, *options)
    (provider, *_), (fetch, *_) = SETTINGS["openclaw"]
    tools = "web_search and local_web_read"
    try:
        run("config", "set", provider, "miga")
    except Failed as e:
        if "invalid" not in str(e).lower():
            raise
        tools = "local_web_search and local_web_read"       # an old version, without web providers: it gets a second tool instead
    run("config", "set", fetch, "false")
    if url != URL:
        _say(f"! Run: openclaw config set plugins.entries.miga.config.baseUrl {url}")
    return f"{tools}; web_fetch is off"


def _uninstall(run):
    """Every version leaves something behind, and the old ones refuse to start if the setting outlives the files: so the files go last."""
    trouble = ""
    for command in (("plugins", "uninstall", "miga", "--force"), ("config", "unset", "plugins.entries.miga")):
        try:
            run(*command)
        except Failed as e:
            trouble = e
    if _shown(run, "plugins.entries.miga").strip():
        raise Failed(f"it did not let go of the plugin: {trouble}")
    shutil.rmtree(FOLDERS["openclaw"](), ignore_errors=True)


def _disconnect_openclaw():
    run = _program("openclaw")
    _say(SLOW)
    _put_back("openclaw", run)
    _uninstall(run)


# ── What the rest of Miga calls ──
RESTART = {"claude-desktop": "Quit it completely and open it again", "openclaw": "Restart its gateway", "hermes": "Restart its open sessions and its gateway"}


def _say(text):
    print(text, flush=True)


def present():
    """The agents that are on this machine."""
    def here(name, agent):
        return any(f.parent.is_dir() for f in agent.files()) if agent and agent.entry else bool(_find(name))
    return [name for name, agent in AGENTS.items() if here(name, agent)]


def connected(name):
    """Whether Miga is in the settings of that agent. It raises Failed if they cannot be read."""
    return FOLDERS[name]().is_dir() if name in FOLDERS else bool(_entries(AGENTS[name]))


def _each(names, work, everyone):
    """One that fails does not stop the others. Returns whether all went well."""
    if unknown := [n for n in names if n not in AGENTS and n != "all"]:
        raise SystemExit(f"✗ unknown agent: {', '.join(unknown)}. Known: {', '.join(AGENTS)}. Any other: {DOCS}")
    here, fine = present(), True
    chosen = dict.fromkeys(n for name in names for n in (everyone(here) if name == "all" else [name]))
    if not chosen:
        _say("There is none.")
    for name in chosen:
        try:
            if name not in here:
                raise Failed("it is not on this machine, or it was never opened")
            work(name)
        except Exception as e:      # whatever happens to one, the others go on
            fine = False
            _say(f"✗ {name}: {str(e)[-1000:] if isinstance(e, Failed) else f'{type(e).__name__}: {e}'}")
    return fine


def connect(names, url=URL):
    """Connects those agents to the Miga at that address, and says how it went."""
    def work(name):
        plugin = {"hermes": _connect_hermes, "openclaw": _connect_openclaw}.get(name)
        try:
            tools = plugin(url) if plugin else _connect_mcp(name, url) or "web_search and web_read"
        except Failed as e:
            raise Failed(f"{e}\n  Other ways: {DOCS}" + (f"\n  To leave it as it was: {home.typed()} disconnect {name}" if plugin and connected(name) else "")) from None
        _say(f"✓ {name} has {tools}. {RESTART.get(name, 'Restart its open sessions')}. To undo: {home.typed()} disconnect {name}")
    return _each(names, work, lambda here: here)


def disconnect(names):
    """Disconnects those agents and puts back what they had, and says how it went."""
    def work(name):
        if name in FOLDERS:
            {"hermes": _disconnect_hermes, "openclaw": _disconnect_openclaw}[name]()
            _forget(name)
        else:
            _disconnect_mcp(name)
        _say(f"✓ Disconnected from {name}. {RESTART.get(name, 'Restart its open sessions')}.")
    return _each(names, work, lambda here: touched())


def touched():
    """Those that have Miga, or may have it."""
    return [name for name in present() if _state(name) != "not connected"]


def renew(url=URL):
    """Agents that start Miga with a command wrote down where it was. After an update, or if it was in Docker, it may not be there any more."""
    for name in present():
        agent = AGENTS[name]
        with contextlib.suppress(Failed):
            for f, path in _entries(agent) if agent else ():
                entry = _read(f)
                for key in path:
                    entry = entry[key]
                if isinstance(entry, dict) and "docker" in str(entry.get("command", "")) or agent.entry is _stdio and entry != _stdio(url):
                    connect([name], url)
                    break


def _state(name):
    try:
        return "connected" if connected(name) else "not connected"
    except Failed as e:
        return f"unknown: {e}"


def show():
    """Prints the agents of this machine, and whether they are connected."""
    here = {name: _state(name) for name in present()}
    for name, state in here.items():
        _say(f"  {name:<16}{state}")
    if not here:
        _say("  None of the agents that Miga knows is on this machine.")
    if rest := [n for n, state in here.items() if state == "not connected"]:
        _say(f"Connect one with: {home.typed()} connect {rest[0]}, or all of them with: {home.typed()} connect all")
    _say(f"Any other: {DOCS}")


def main(args, url=URL):
    action, *names = args
    if action == "agents":
        return show()
    if not names:
        _say(__doc__.split("\n\n")[1])
        return 2
    return 0 if (connect(names, url) if action == "connect" else disconnect(names)) else 1
