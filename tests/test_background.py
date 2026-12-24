"""The service without Docker: its settings, that there is only one, and that it is opened again when it fails."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from miga import background, home, setup


class Folder(unittest.TestCase):
    def setUp(self):
        # With a space and letters that are not English: people are called that.
        d = tempfile.TemporaryDirectory(prefix="Peña García ", ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.home = Path(d.name) / ".miga"
        folders = {n: self.home / n.lower() for n in ("BIN", "APP", "SEARXNG", "DATA", "LOG")}
        p = mock.patch.multiple(home, HOME=self.home, **folders)
        p.start()
        self.addCleanup(p.stop)


class Settings(Folder):
    def write(self, text, **how):
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / ".env").write_text(text, encoding="utf-8", **how)

    def test_the_file_that_docker_reads_means_the_same(self):
        self.write("\ufeff# a comment\r\nMIGA_PORT=8899   # why\r\nMIGA_HOSTS='mi-pc,mi-pc.lan'\r\n#MIGA_REDDIT=1\r\n\r\n", newline="")
        with mock.patch.dict(os.environ, clear=True):
            home.load()
            self.assertEqual((os.environ["PORT"], os.environ["HOSTS"], os.environ.get("REDDIT")), ("8899", "mi-pc,mi-pc.lan", None))
            self.assertEqual(home.address(), "http://127.0.0.1:8899")

    def test_the_environment_wins_and_no_file_is_fine(self):
        with mock.patch.dict(os.environ, {"MIGA_PORT": "9000", "MIGA_BIND": "0.0.0.0"}, clear=True):
            self.assertEqual(home.address(), "http://127.0.0.1:9000")
            self.write("MIGA_PORT=8899\n")
            home.load()
            self.assertEqual((os.environ["PORT"], os.environ["LISTEN"]), ("9000", "0.0.0.0"))

    def test_one_setting_changes_and_the_rest_stay(self):
        self.write("# mine\nMIGA_PORT=1\nMIGA_HOSTS=ñandú\n")
        home.change("MIGA_PORT", 8891)
        self.assertEqual((self.home / ".env").read_text(encoding="utf-8"), "# mine\nMIGA_HOSTS=ñandú\nMIGA_PORT=8891\n")


class Goodbye(Folder):
    @unittest.skipIf(background.WINDOWS, "there another program deletes it, once this one has ended")
    def test_it_deletes_its_own_and_nothing_else(self):
        for name in ("app/1/lib", "data", "photos"):
            (self.home / name).mkdir(parents=True)
        (self.home / ".env").write_text("MIGA_PORT=1\n")
        with mock.patch.object(background, "stop"), mock.patch.object(background, "unregister"), mock.patch("builtins.print"):
            setup.uninstall()
            self.assertEqual([p.name for p in self.home.iterdir()], ["photos"])
            (self.home / "photos").rmdir()
            setup.uninstall()
        self.assertFalse(self.home.exists())


class Patience(unittest.TestCase):
    def test_a_program_that_hangs_is_a_failure(self):
        hang = [sys.executable, "-c", "import time; time.sleep(30)"]
        self.assertTrue(background._run(*hang, check=False, wait=0.5).returncode)
        with self.assertRaisesRegex(background.Problem, "no answer"):
            background._run(*hang, wait=0.5)


class OnlyOne(Folder):
    def test_a_second_one_is_told_so(self):
        self.assertIsNone(background.pid())
        with background.the_only_one():
            self.assertEqual(background.pid(), os.getpid())
            with self.assertRaisesRegex(background.Problem, "already running"), background.the_only_one():
                pass
        self.assertIsNone(background.pid(), "the pid of one that ended may be another program by now")

    def test_one_that_was_killed_leaves_no_trace(self):
        code = f"import os, sys, time; from miga import background, home; home.HOME = __import__('pathlib').Path({str(self.home)!r})\n" \
               "with background.the_only_one(): print(os.getpid(), flush=True); time.sleep(60)"
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
        self.addCleanup(p.stdout.close)
        pid = int(p.stdout.readline())       # on Windows, the Python of a virtual environment opens another one, which is the one that works
        self.assertEqual(background.pid(), pid)
        os.kill(pid, 9)
        p.wait()
        self.assertIsNone(background.pid())


class Watcher(Folder):
    def watch(self, service, env=()):
        """The real watcher, with `service` in the place of ours."""
        code = (f"import sys\nfrom pathlib import Path\nfrom miga import background, home\nhome.HOME = Path({str(self.home)!r}); home.LOG = home.HOME / 'log'\n"
                f"real = background.subprocess.Popen\nbackground.subprocess.Popen = lambda command, **k: real([sys.executable, '-c', {service!r}], **k)\n"
                "background.watch()")
        p = subprocess.Popen([sys.executable, "-c", code])
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait()))
        return p

    def until(self, what, seconds=20):
        end = time.monotonic() + seconds
        while not (it := what()):
            self.assertLess(time.monotonic(), end, "it takes too long")
            time.sleep(0.05)
        return it

    def test_it_is_opened_again_when_it_fails_and_left_alone_when_it_ends_well(self):
        said = self.home / "said"
        p = self.watch(f"import sys; f = open({str(said)!r}, 'a'); f.write('x'); f.close(); sys.exit(len(open({str(said)!r}).read()) < 2)")
        self.assertEqual(p.wait(30), 0)
        self.assertEqual(said.read_text(), "xx")

    def test_what_it_watches_ends_with_it(self):
        said = self.home / "said"
        p = self.watch(f"import os, time; f = open({str(said)!r}, 'w'); f.write(str(os.getpid()) + '.'); f.close(); time.sleep(120)")
        child = int(self.until(lambda: said.exists() and said.read_text().endswith(".") and said.read_text()[:-1]))
        p.terminate()       # on Windows, this is being killed without a word
        p.wait(30)
        self.until(lambda: not alive(child))


def alive(pid):
    if sys.platform == "win32":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x100000, False, pid)
        if not h:
            return False
        ended = ctypes.windll.kernel32.WaitForSingleObject(h, 0) == 0
        ctypes.windll.kernel32.CloseHandle(h)
        return not ended
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


if __name__ == "__main__":
    unittest.main()
