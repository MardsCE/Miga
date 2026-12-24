"""Connecting agents and leaving them as they were. With fake programs and a HOME of its own: nothing of this machine is read or changed."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from miga import agents

WINDOWS = os.name == "nt"
COMMANDS = ("claude", "codex", "opencode", "gemini", "hermes", "openclaw")
MCP = "http://127.0.0.1:8890/mcp"


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        # A name with everything that commands on Windows get wrong.
        self.home = Path(folder.name).resolve() / "José & co (x)"
        self.bin = self.home / "bin"
        self.bin.mkdir(parents=True)
        shutil.copy(Path(__file__).with_name("fake_agent.py"), self.bin)
        for name in COMMANDS:
            self.install(name)
        self.local, self.roaming = self.home / "AppData" / "Local", self.home / "AppData" / "Roaming"
        ours = {"HOME": self.home, "USERPROFILE": self.home, "APPDATA": self.roaming, "LOCALAPPDATA": self.local, "PATH": self.bin}
        theirs = ("XDG_CONFIG_HOME", "HERMES_HOME", "OPENCLAW_STATE_DIR", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "GEMINI_CLI_HOME")
        for patch in (mock.patch.dict(os.environ, {k: str(v) for k, v in ours.items()}), mock.patch.object(agents, "HOME", self.home / ".miga"),
                      mock.patch.object(agents, "SHARED", []), mock.patch("os.fsync")):      # a busy disk takes seconds for each
            patch.start()
            self.addCleanup(patch.stop)
        for name in theirs:
            os.environ.pop(name, None)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.home)
        self.settings = agents._settings("Code") / "User"
        self.desktop = agents._settings("Claude")
        self.cursor = self.home / ".cursor"
        for f in (self.settings, self.desktop, self.cursor):
            f.mkdir(parents=True)

    def install(self, name):
        """A command that runs our fake, made the way npm makes them on each system."""
        if WINDOWS:
            (self.bin / f"{name}.cmd").write_text(f'@ECHO off\r\n"{sys.executable}" -I "%~dp0fake_agent.py" {name} %*\r\n', newline="")
        else:
            f = self.bin / name
            f.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "${{0%/*}}/fake_agent.py" {name} "$@"\n')
            f.chmod(0o755)

    def odd(self, *what):
        (self.bin / "odd").write_text(" ".join(what))

    def calls(self, name):
        f = self.bin / "calls.json"
        return [c[1:] for c in (json.loads(f.read_text(encoding="utf-8")) if f.exists() else []) if c[0] == name]

    def file(self, name):
        root = {"hermes": self.local / "hermes" if WINDOWS else self.home / ".hermes", "openclaw": self.home / ".openclaw"}[name]
        return root / "settings.json"

    def write(self, file, data):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8", newline="")

    def read(self, file):
        return json.loads(file.read_text(encoding="utf-8"))

    def do(self, work, *args, fails=False):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            fine = work(*args)
        self.assertEqual(fine, not fails, out.getvalue())
        return out.getvalue()

    def connect(self, *names, url=agents.URL, fails=False):
        return self.do(agents.connect, names, url, fails=fails)

    def disconnect(self, *names, fails=False):
        return self.do(agents.disconnect, names, fails=fails)


class Everyone(Base):
    def test_all_of_them_in_and_out(self):
        self.assertEqual(agents.present(), list(agents.AGENTS))
        self.assertFalse(any(map(agents.connected, agents.AGENTS)))
        out = self.connect("all")
        self.assertEqual(out.count("✓"), 9, out)
        self.assertTrue(all(map(agents.connected, agents.AGENTS)))
        self.connect("all")                 # again, as when Miga is updated
        out = self.disconnect("all")
        self.assertEqual(out.count("✓"), 9, out)
        self.assertFalse(any(map(agents.connected, agents.AGENTS)))
        self.assertEqual(self.disconnect("all"), "There is none.\n")
        self.assertEqual(list(self.home.rglob("*.miga-new")), [])

    def test_what_each_one_gets(self):
        self.connect("claude", "codex", "gemini", "opencode", "cursor", "vscode", url="http://127.0.0.1:8891")
        url = "http://127.0.0.1:8891/mcp"
        self.assertEqual(self.read(self.home / ".claude.json"), {"mcpServers": {"miga": {"type": "http", "url": url}}})
        self.assertEqual((self.home / ".codex" / "config.toml").read_text(), f'[mcp_servers.miga]\nurl = "{url}"\n')
        self.assertEqual(self.read(self.home / ".gemini" / "settings.json")["mcpServers"]["miga"]["url"], url)
        self.assertEqual(self.read(self.home / ".config" / "opencode" / "opencode.json"), {"mcp": {"servers": {"miga": {"type": "remote", "url": url}}}})
        self.assertEqual(self.read(self.cursor / "mcp.json"), {"mcpServers": {"miga": {"url": url}}})
        self.assertEqual(self.read(self.settings / "mcp.json"), {"servers": {"miga": {"type": "http", "url": url}}})     # as `code --add-mcp` writes it

    def test_one_that_fails_does_not_stop_the_others(self):
        self.odd("no-codex")
        (self.bin / ("gemini.cmd" if WINDOWS else "gemini")).unlink()
        out = self.connect("codex", "gemini", "claude", fails=True)
        self.assertRegex(out, r"(?s)✗ codex: .*I do not feel like it.*Other ways: http.*✗ gemini: it is not on this machine.*✓ claude")

    def test_nobody_is_connected_if_a_name_is_wrong(self):
        with self.assertRaisesRegex(SystemExit, "unknown agent: clod. Known: claude, claude-desktop"):
            agents.connect(["claude", "clod"])
        self.assertEqual(self.calls("claude"), [])

    def test_the_command(self):
        def miga(*args):
            p = subprocess.run([sys.executable, "-m", "miga", *args], capture_output=True, encoding="utf-8",
                               env={**os.environ, "PYTHONPATH": str(Path(agents.__file__).parent.parent), "PYTHONIOENCODING": "utf-8", "MIGA_HOME": str(self.home / ".miga")})
            return p.returncode, p.stdout + p.stderr
        code, out = miga("agents")
        self.assertRegex(out, r"(?s)claude +not connected.*cursor +not connected.*miga'? connect claude")
        self.assertEqual(code, 0)
        self.assertEqual(miga("connect", "cursor")[0], 0)
        self.assertRegex(miga("agents")[1], r"cursor +connected")
        self.assertEqual(miga("connect")[0], 2)
        code, out = miga("disconnect", "nobody")
        self.assertEqual((code, "unknown agent" in out, "Traceback" in out), (1, True, False))

    @unittest.skipIf(WINDOWS, "there it is always UTF-8 or replaced")
    def test_a_terminal_without_our_symbols(self):
        p = subprocess.run([sys.executable, "-m", "miga", "connect", "cursor"], capture_output=True,
                           env={**os.environ, "PYTHONPATH": str(Path(agents.__file__).parent.parent), "PYTHONIOENCODING": "cp1252", "MIGA_HOME": str(self.home / ".miga")})
        self.assertEqual(p.returncode, 0, p.stderr)


class Mcp(Base):
    def test_opencode_before_version_2(self):
        self.odd("opencode1")
        self.connect("opencode")
        file = self.home / ".config" / "opencode" / "opencode.jsonc"
        self.assertEqual(self.read(file), {"mcp": {"miga": {"type": "remote", "url": MCP}}})
        self.write(file, '{\n  // my model\n  "model": "x",\n  "mcp": {\n    "miga": {"type": "remote", "url": "' + MCP + '"},\n  },\n}\n')
        self.disconnect("opencode")
        self.assertEqual(file.read_text(encoding="utf-8"), '{\n  // my model\n  "model": "x",\n}\n')

    def test_opencode_in_both_ways_at_once(self):
        folder = self.home / ".config" / "opencode"
        self.write(folder / "opencode.json", {"mcp": {"miga": {"url": MCP}, "servers": {"miga": {"url": MCP}, "x": {}}}})
        self.disconnect("opencode")
        self.assertEqual(self.read(folder / "opencode.json"), {"mcp": {"servers": {"x": {}}}})

    def test_a_program_that_says_yes_and_does_nothing(self):
        with mock.patch.dict(agents.AGENTS, codex=agents.AGENTS["codex"]._replace(add="mcp remove miga {}")):
            self.assertIn("said yes, but miga is not in", self.connect("codex", fails=True))

    def test_claude_desktop_gets_a_command_that_works(self):
        self.connect("claude-desktop", url="http://127.0.0.1:9")            # nobody answers there
        d = self.read(self.desktop / "claude_desktop_config.json")["mcpServers"]["miga"]
        self.assertTrue(Path(d["command"]).is_absolute(), d)
        self.assertEqual(d["args"][-2:], ["stdio", "http://127.0.0.1:9/mcp"])
        ask = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"
        env = {**os.environ, "PATH": "", "PYTHONPATH": str(Path(agents.__file__).parent.parent)}
        p = subprocess.run([d["command"], *d["args"]], input=ask, capture_output=True, encoding="utf-8", env=env, timeout=60)
        self.assertIn("Miga does not answer", json.loads(p.stdout)["error"]["message"])
        self.connect("claude-desktop")
        self.assertEqual(self.read(self.desktop / "claude_desktop_config.json")["mcpServers"]["miga"]["args"][-1], "stdio")

    def test_the_command_is_the_one_that_stays_after_an_update(self):
        name = "miga.exe" if WINDOWS else "miga"
        (self.bin / name).write_text("")
        called = str(self.bin / "miga")         # on Windows, it arrives without .exe
        with mock.patch.object(sys, "argv", [called, "connect"]):
            self.assertEqual(agents._miga(), [str(self.bin / name)])

    def test_after_an_update_the_commands_that_point_to_docker_are_changed(self):
        docker = {"command": "docker", "args": ["exec", "-i", "miga-server-1", ".venv/bin/python", "-m", "miga", "stdio"]}
        theirs = {"command": "docker", "args": ["run", "another"]}
        for f in (self.desktop / "claude_desktop_config.json", self.cursor / "mcp.json"):       # written by install.sh, and by hand
            self.write(f, {"mcpServers": {"miga": docker, "other": theirs}})
        self.connect("vscode")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            agents.renew()
        self.assertEqual(out.getvalue().count("✓"), 2, out.getvalue())
        self.assertEqual(self.read(self.desktop / "claude_desktop_config.json"), {"mcpServers": {"miga": agents._stdio(agents.URL), "other": theirs}})
        self.assertEqual(self.read(self.cursor / "mcp.json"), {"mcpServers": {"miga": {"url": MCP}, "other": theirs}})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            agents.renew()
        self.assertEqual(out.getvalue(), "")

    def test_the_one_that_install_sh_left_is_replaced(self):
        file = self.desktop / "claude_desktop_config.json"
        self.write(file, {"mcpServers": {"miga": {"command": "docker", "args": ["exec"]}, "x": {"command": "y"}}})
        self.connect("claude-desktop")
        self.assertNotEqual(self.read(file)["mcpServers"]["miga"]["command"], "docker")
        self.disconnect("claude-desktop")
        self.assertEqual(self.read(file), {"mcpServers": {"x": {"command": "y"}}})


class Files(Base):
    TEXT = '{\n    // mine\n    "mcpServers": {\n        "x": {"url": "http://y"},\n    },\n}\n'

    def setUp(self):
        super().setUp()
        self.mcp = self.cursor / "mcp.json"

    def test_the_file_comes_back_as_it_was(self):
        for text in (self.TEXT, "\ufeff" + self.TEXT.replace("\n", "\r\n"), "{}", '{"mcpServers": {}}'):
            self.write(self.mcp, text)
            self.connect("cursor")
            self.disconnect("cursor")
            self.assertEqual(self.mcp.read_bytes().decode(), text)
            (self.cursor / "mcp.json.before-miga").unlink()

    def test_the_copy_is_of_the_first_time(self):
        self.write(self.mcp, self.TEXT)
        self.connect("cursor")
        self.connect("cursor", url="http://127.0.0.1:8891")
        self.assertEqual((self.cursor / "mcp.json.before-miga").read_text(encoding="utf-8"), self.TEXT)

    def test_what_cannot_be_understood_stays(self):
        for text in ('{"mcpServers": {', "mcpServers: x", '{"mcpServers": []}', "\udcff\udcfe"):
            data = text.encode(errors="surrogateescape")
            self.mcp.write_bytes(data)
            out = self.connect("cursor", fails=True)
            self.assertRegex(out, r'mcp\.json was left as it is \(.*By hand: inside "mcpServers", add "miga": \{"url": "http://127')
            self.assertEqual(self.mcp.read_bytes(), data)
        self.mcp.write_text("{")
        self.assertIn("cannot read", agents._state("cursor"))
        self.assertIn("cannot read", self.disconnect("cursor", fails=True))
        self.assertEqual(sorted(f.name for f in self.cursor.iterdir()), ["mcp.json"])

    def test_a_disk_that_fails_leaves_the_old_one(self):
        self.write(self.mcp, self.TEXT)
        for what in ("os.replace", "os.fsync"):
            with mock.patch(what, side_effect=OSError("disk full")):
                self.assertIn("was left as it is (disk full)", self.connect("cursor", fails=True))
            self.assertEqual(sorted(f.name for f in self.cursor.iterdir()), ["mcp.json"])
            self.assertEqual(self.mcp.read_text(encoding="utf-8"), self.TEXT)

    def test_on_windows_a_file_can_be_busy_for_a_moment(self):
        busy, replace = [PermissionError("in use")] * 2, os.replace

        def try_it(*files):
            if busy:
                raise busy.pop()
            replace(*files)
        with mock.patch.object(agents, "SYSTEM", "Windows"), mock.patch("os.replace", try_it), mock.patch("time.sleep") as slept:
            agents._replace(self.mcp, b"new")
        self.assertEqual((self.mcp.read_text(), slept.call_count), ("new", 2))

    def test_another_program_writes_at_the_same_time(self):
        self.write(self.mcp, self.TEXT)

        def meanwhile(text, *_):
            self.mcp.write_text("{}")
            return text + " "
        with mock.patch.object(agents.jsonc, "put", meanwhile):
            self.assertIn("another program is changing it", self.connect("cursor", fails=True))
        self.assertEqual(self.mcp.read_text(), "{}")

    @unittest.skipIf(WINDOWS, "permissions and links of Unix")
    def test_links_and_permissions(self):
        real = self.home / "dotfiles" / "cursor.json"
        self.write(real, self.TEXT)
        real.chmod(0o600)
        self.mcp.symlink_to(real)
        self.connect("cursor")
        self.assertTrue(self.mcp.is_symlink())
        self.assertIn("miga", real.read_text(encoding="utf-8"))
        self.assertEqual([oct(f.stat().st_mode & 0o777) for f in (real, self.cursor / "mcp.json.before-miga")], ["0o600"] * 2)
        self.disconnect("cursor")
        self.assertEqual(real.read_text(encoding="utf-8"), self.TEXT)
        if os.getuid():
            real.chmod(0o400)
            self.assertIn("it is read-only", self.connect("cursor", fails=True))


class Hermes(Base):
    THEIRS = {"web.search_backend": "exa", "web.extract_backend": "firecrawl", "web.keyless_rescue": "true", "model": "x"}
    OURS = {"web.search_backend": "miga", "web.extract_backend": "miga", "web.keyless_rescue": "false"}

    def now(self):
        d = self.read(self.file("hermes"))
        d.pop("plugin", None)
        return d

    def test_what_it_had_comes_back(self):
        for theirs in (self.THEIRS, {"model": "x"}, {**self.THEIRS, "web.keyless_rescue": "false"}):
            self.write(self.file("hermes"), theirs)
            self.connect("hermes")
            self.assertEqual(self.now(), {**theirs, **self.OURS})
            self.assertIn(["plugins", "enable", "miga", "--no-allow-tool-override"], self.calls("hermes"))
            self.connect("hermes")
            self.assertNotIn("!", self.disconnect("hermes"))
            self.assertEqual(self.now(), theirs)
            self.assertFalse((self.file("hermes").parent / "plugins" / "miga").exists())
            self.assertEqual(list((self.home / ".miga" / ".previous").iterdir()), [])

    def test_what_was_changed_since_is_theirs(self):
        self.write(self.file("hermes"), self.THEIRS)
        self.connect("hermes")
        self.write(self.file("hermes"), {**self.OURS, "web.search_backend": "tavily", "web.keyless_rescue": "true"})
        self.disconnect("hermes")
        self.assertEqual(self.now(), {"web.search_backend": "tavily", "web.extract_backend": "firecrawl", "web.keyless_rescue": "true"})

    def test_connected_by_install_sh(self):
        for where in (self.home / ".miga", self.home / "copy of the repository"):
            for again in (False, True):
                self.write(self.file("hermes"), self.OURS)
                self.write(self.file("hermes").parent / "plugins" / "miga" / "plugin.yaml", "")
                for key, value in self.THEIRS.items():
                    self.write(where / ".previous" / f"hermes.{key}", value)
                os.chdir(where)
                if again:
                    self.connect("hermes")
                self.disconnect("hermes")
                self.assertEqual(self.now(), {k: v for k, v in self.THEIRS.items() if k != "model"})
                self.assertFalse((where / ".previous" / "hermes.web.search_backend").exists())

    def test_connected_by_somebody_who_did_not_write_it_down(self):
        self.write(self.file("hermes"), self.OURS)
        self.write(self.file("hermes").parent / "plugins" / "miga" / "plugin.yaml", "")
        self.connect("hermes")
        out = self.disconnect("hermes")
        self.assertRegex(out, "! web.keyless_rescue stays off: what it had before Miga is not written here.*hermes config unset web.keyless_rescue")
        self.assertEqual(self.now(), {"web.keyless_rescue": "false"})

    def test_if_it_cannot_be_read_nothing_is_touched(self):
        self.write(self.file("hermes"), self.THEIRS)
        self.odd("confused")
        self.assertIn("being changed by another process", self.connect("hermes", fails=True))
        self.assertEqual(self.now(), self.THEIRS)
        self.assertFalse((self.file("hermes").parent / "plugins").exists())
        self.assertFalse((self.home / ".miga").exists())

    def test_if_it_refuses_the_plugin_nothing_is_left(self):
        self.write(self.file("hermes"), self.THEIRS)
        self.odd("refuses")
        out = self.connect("hermes", fails=True)
        self.assertIn("cannot download", out)
        self.assertNotIn("To leave it as it was", out)
        self.assertEqual(self.now(), self.THEIRS)
        self.assertFalse(agents.connected("hermes"))

    def test_another_address(self):
        self.assertIn("! Set MIGA_URL=http://127.0.0.1:8891 in", self.connect("hermes", url="http://127.0.0.1:8891"))


class OpenClaw(Base):
    THEIRS = {"tools.web.search.provider": "brave", "tools.web.fetch.enabled": "true", "other": "x"}

    def now(self):
        return self.read(self.file("openclaw"))

    def test_what_it_had_comes_back(self):
        for theirs in (self.THEIRS, {"other": "x"}):
            self.write(self.file("openclaw"), theirs)
            self.assertIn("web_search and local_web_read; web_fetch is off", self.connect("openclaw"))
            now = self.now()
            self.assertEqual((now["tools.web.search.provider"], now["tools.web.fetch.enabled"]), ("miga", "false"))
            self.connect("openclaw")
            self.disconnect("openclaw")
            self.assertEqual(self.now(), theirs)
            self.assertFalse(agents.connected("openclaw"))
        # The path of the plugin arrives whole, with its spaces, its & and its accent.
        install = [c for c in self.calls("openclaw") if c[:2] == ["plugins", "install"] and "--help" not in c]
        self.assertEqual(install[0], ["plugins", "install", str(self.home / ".miga" / ".plugins" / "openclaw"), "--force", "--accept-capabilities"])

    def test_a_provider_that_is_not_there_any_more(self):
        self.write(self.file("openclaw"), {"tools.web.search.provider": "uninstalled", "other": "x"})
        self.connect("openclaw")
        self.assertIn("! tools.web.search.provider had uninstalled, and openclaw does not take it back", self.disconnect("openclaw"))
        self.assertEqual(self.now(), {"other": "x"})

    def test_an_old_version(self):
        self.odd("openclaw-old")
        theirs = {"tools.web.fetch.enabled": "true"}
        self.write(self.file("openclaw"), theirs)
        for _ in range(2):          # it does not install a plugin over itself
            self.assertIn("local_web_search and local_web_read", self.connect("openclaw"))
        self.assertEqual(self.now(), {"plugins.entries.miga": {"enabled": True}, "tools.web.fetch.enabled": "false"})
        self.disconnect("openclaw")
        self.assertEqual(self.now(), theirs)
        self.assertFalse(agents.connected("openclaw"))

    def test_the_files_stay_while_its_settings_name_them(self):
        self.odd("openclaw-old")
        self.connect("openclaw")
        self.odd("openclaw-old", "stubborn")
        with mock.patch.object(shutil, "rmtree") as removed:
            data = self.now()
            self.assertIn("plugins.entries.miga", data)
            with mock.patch.object(agents, "_shown", lambda run, key: "{}" if "entries" in key else ""):
                self.assertIn("did not let go of the plugin", self.disconnect("openclaw", fails=True))
        removed.assert_not_called()

    def test_connected_by_install_sh(self):
        self.connect("openclaw")
        for file, value in (("openclaw.search", "brave"), ("openclaw.fetch", "")):
            self.write(self.home / ".miga" / ".previous" / file, value)
        self.connect("openclaw")
        self.disconnect("openclaw")
        self.assertEqual(self.now(), {"tools.web.search.provider": "brave"})


class Systems(Base):
    """Where things are on each system, from any of them."""

    def on(self, system):
        patch = mock.patch.object(agents, "SYSTEM", system)
        patch.start()
        self.addCleanup(patch.stop)

    def test_places(self):
        for system, vscode, claude in (("Linux", ".config/Code/User/mcp.json", ".config/Claude"), ("Windows", "AppData/Roaming/Code/User/mcp.json", "AppData/Roaming/Claude"),
                                       ("Darwin", "Library/Application Support/Code/User/mcp.json", "Library/Application Support/Claude")):
            with self.subTest(system):
                self.on(system)
                self.assertEqual(agents.AGENTS["vscode"].files(), [self.home / vscode])
                self.assertEqual(agents.AGENTS["claude-desktop"].files(), [self.home / claude / "claude_desktop_config.json"])
        self.on("Windows")
        self.assertEqual(agents.FOLDERS["hermes"](), self.local / "hermes" / "plugins" / "miga")
        os.environ["HERMES_HOME"] = str(self.home / "h")
        self.assertEqual(agents.FOLDERS["hermes"](), self.home / "h" / "plugins" / "miga")

    def test_claude_desktop_from_the_microsoft_store(self):
        self.on("Windows")
        name = "claude_desktop_config.json"
        usual = self.roaming / "Claude" / name
        older = self.local / "Packages" / "Claude_pzs8sxrjxfjjc" / "LocalCache" / "Roaming" / "Claude" / name
        newer = self.local / "Claude-Data" / "claude_pzs8sxrjxfjjc" / name
        theirs = {"mcpServers": {"x": {"command": "y"}}}
        has = lambda f: f.exists() and "miga" in self.read(f).get("mcpServers", {})      # noqa: E731

        older.parent.mkdir(parents=True)
        self.connect("claude-desktop")
        self.assertEqual((has(older), usual.exists()), (True, False))
        self.disconnect("claude-desktop")
        older.unlink()
        # Without a file of its own it reads the usual one: a new one would hide it.
        self.write(usual, theirs)
        self.connect("claude-desktop")
        self.assertEqual((has(usual), older.exists()), (True, False))
        self.disconnect("claude-desktop")
        self.write(older, theirs)
        newer.parent.mkdir(parents=True)
        self.connect("claude-desktop")
        self.assertEqual((has(usual), has(older), has(newer)), (True, True, True))
        self.disconnect("claude-desktop")
        self.assertEqual((has(usual), has(older), has(newer)), (False, False, False))
        self.assertEqual(self.read(usual), theirs)

    def test_the_claude_that_opens_the_desktop_program_is_not_claude_code(self):
        self.on("Windows")
        store = self.local / "Microsoft" / "WindowsApps"
        store.mkdir(parents=True)
        for f in self.bin.glob("claude*"):
            f.rename(store / f.name)
        os.environ["PATH"] = os.pathsep.join(map(str, (store, self.bin)))
        self.assertIsNone(agents._find("claude"))
        self.assertIsNotNone(agents._find("codex"))

    def test_programs_that_are_not_in_the_path(self):
        for f in self.bin.glob("claude*"):
            f.rename((self.home / ".local" / "bin" / f.name).parent.mkdir(parents=True, exist_ok=True) or self.home / ".local" / "bin" / f.name)
        shutil.copy(self.bin / "fake_agent.py", self.home / ".local" / "bin")
        self.connect("claude")
        self.assertTrue(agents.connected("claude"))

    def test_the_line_for_cmd(self):
        os.environ["COMSPEC"] = r"C:\Windows\system32\cmd.exe"
        self.assertEqual(agents._line([r"C:\a b\x.CMD", "plugins", "R&D (1)"]), r'C:\Windows\system32\cmd.exe /d /s /c ""C:\a b\x.CMD" "plugins" "R&D (1)""')
        self.assertEqual(agents._line(["/bin/x", 'a"b']), ["/bin/x", 'a"b'])
        with self.assertRaises(agents.Failed):
            agents._line(["x.cmd", 'a" & calc'])

    def test_a_program_that_never_ends(self):
        with mock.patch.object(agents, "TIMEOUT", .01):
            self.assertIn("did not finish in 0.01 s", self.connect("codex", fails=True))
