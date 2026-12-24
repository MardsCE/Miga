"""What people download has to agree with itself: one version everywhere, and a compose.yml that survives a Windows pipe."""
import json
import re
import textwrap
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
read = lambda name: (ROOT / name).read_text(encoding="utf-8")


class Release(unittest.TestCase):
    def test_one_version_everywhere(self):
        version = tomllib.loads(read("pyproject.toml"))["project"]["version"]
        found = {"compose.yml": re.search(r"image: ghcr\.io/mardsce/miga:(\S+)", read("compose.yml"))[1],
                 "server.py": re.search(r'"miga", version="([^"]+)"', read("miga/server.py"))[1],
                 "hermes": re.search(r'^version: "?([^"\n]+)', read("miga/plugins/hermes/plugin.yaml"), re.M)[1],
                 "openclaw": json.loads(read("miga/plugins/openclaw/package.json"))["version"],
                 "openclaw.plugin": json.loads(read("miga/plugins/openclaw/openclaw.plugin.json"))["version"],
                 "changelog": re.search(r"^## (\S+)", read("CHANGELOG.md"), re.M)[1]}
        self.assertEqual(found, dict.fromkeys(found, version))

    def test_compose_is_plain_ascii(self):
        self.assertTrue(read("compose.yml").isascii(), "Windows PowerShell 5 turns anything else into ? when it goes through a pipe")

    def test_compose_needs_no_other_file(self):
        self.assertNotRegex(read("compose.yml"), r"(?m)^\s*(build|env_file|file):|- \./")

    def test_searxng_keeps_its_notes_in_memory(self):
        """On a busy disk every one of them took so long that the engines ran out of time."""
        self.assertIn("    tmpfs: [/tmp]\n", read("compose.yml").partition("  searxng:\n")[2])

    def test_searxng_has_the_same_settings_and_version_with_and_without_docker(self):
        compose = read("compose.yml")
        inside = compose[compose.index("SETTINGS: |\n") + len("SETTINGS: |\n"):compose.index("    healthcheck:")]
        self.assertEqual(textwrap.dedent(inside), read("miga/searxng.yml"))
        self.assertIn(re.search(r"# [\d.]+-(\w+)\. Pinned", compose)[1], re.search(r'COMMIT = "(\w+)"', read("miga/searxng.py"))[1])
