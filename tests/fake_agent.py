"""Pretends to be the command of an agent, with what the real ones were seen to do in December 2026. For tests/test_agents.py.

It is started as: fake_agent.py NAME ARGUMENTS..., writes down each call in calls.json, and does what the file `odd` next to it says.
"""
import json
import os
import shutil
import sys
from pathlib import Path

HERE, HOME = Path(__file__).parent, Path.home()
name, *args = sys.argv[1:]
odd = (HERE / "odd").read_text().split() if (HERE / "odd").exists() else []


def fail(text):
    sys.exit(print(text, file=sys.stderr) or 1)


def load(file):
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


def save(file, data):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data, indent=2), encoding="utf-8")


def servers(file, *path):
    data = node = load(file)
    for key in path:
        node = node.setdefault(key, {})
    return data, node


def mcp(file, path, entry, replaces):
    data, node = servers(file, *path)
    if args[1] == "add":
        if "miga" in node and not replaces:
            fail("MCP server miga already exists in user config")
        node["miga"] = entry(args[-1])
    elif not node.pop("miga", None):
        fail('No MCP server named "miga" in user scope') if not replaces else print("not found")
    save(file, data)


def claude():
    mcp(HOME / ".claude.json", ["mcpServers"], lambda url: {"type": "http", "url": url}, replaces=False)


def gemini():
    mcp(HOME / ".gemini" / "settings.json", ["mcpServers"], lambda url: {"url": url, "type": "http"}, replaces=True)


def codex():
    file = HOME / ".codex" / "config.toml"
    file.parent.mkdir(exist_ok=True)
    old = file.read_text() if file.exists() else ""
    old = old.partition("[mcp_servers.miga]")[0]
    file.write_text(old + (f'[mcp_servers.miga]\nurl = "{args[-1]}"\n' if args[1] == "add" else ""))


def opencode():
    first = "opencode1" in odd
    if "--help" in args:
        return print("opencode mcp add [name]\n --url" + ("" if first else "\n --global  Write to the global config"))
    if first and "--global" in args:
        fail("opencode mcp add [name]")
    folder = HOME / ".config" / "opencode"
    mcp(folder / ("opencode.jsonc" if first else "opencode.json"), ["mcp"] if first else ["mcp", "servers"], lambda url: {"type": "remote", "url": url}, True)


def config(file, unset):
    """config get | set | unset KEY [VALUE]"""
    data = load(file)
    action, key, *value = args[1:]
    if action == "get":
        if "confused" in odd:
            fail("Error: the settings file is being changed by another process")
        if key not in data:
            fail(unset.format(key))
        print(json.dumps(data[key], indent=2) if isinstance(data[key], dict) else data[key])
        return print("[notice] log directory unavailable; records dropped")
    if action == "set":
        if value[0] == "uninstalled":
            fail("Config validation failed: web_search provider is not available: uninstalled")
        data[key] = value[0]
    elif key not in data:
        fail(unset.format(key))
    else:
        del data[key]
    save(file, data)


def hermes():
    file = HOME / ".hermes" / "settings.json"
    if os.name == "nt":
        file = Path(os.environ["LOCALAPPDATA"]) / "hermes" / "settings.json"
    if args[0] == "config":
        return config(file, "Config key not set: {}")
    if "refuses" in odd:
        fail("Enable 'miga' refused: cannot download")
    if not (file.parent / "plugins" / "miga" / "plugin.yaml").exists():
        fail("no such plugin")
    save(file, {**load(file), "plugin": args[1]})


def openclaw():
    old, entry = "openclaw-old" in odd, "plugins.entries.miga"
    file, folder = HOME / ".openclaw" / "settings.json", HOME / ".openclaw" / "extensions" / "miga"
    data = load(file)
    if args[0] == "config":
        if old and args[1] == "set" and "search.provider" in args[2]:
            fail("Error: Config validation failed: tools.web.search.provider: Invalid input")
        if args[1:] == ["unset", entry] and ("stubborn" in odd or data.get("tools.web.search.provider") == "miga"):
            fail("Config validation failed: tools.web.search.provider: unknown web_search provider: miga")
        return config(file, "Config path not found: {}" if old else "Config path is valid but unset: {}. The runtime default applies until you set it.")
    if "--help" in args:
        return print("Install a plugin" + ("" if old else "\n  --accept-capabilities  Accept\n  --force  Confirm"))
    if args[1] == "install":
        if folder.exists() and "--force" not in args:
            fail(f"plugin already exists: {folder} (delete it first)")
        if old and any(a.startswith("--") for a in args):
            fail("unknown option")
        shutil.copytree(args[2], folder, dirs_exist_ok=True)
        data[entry] = {"enabled": True}
    elif old:
        data.pop(entry, None)           # and leaves the files
    else:
        shutil.rmtree(folder)
        data[entry] = {"enabled": False}
    save(file, data)


calls = load(HERE / "calls.json") or []
save(HERE / "calls.json", [*calls, [name, *args]])
if f"no-{name}" in odd:
    fail("I do not feel like it")
globals()[name]()
