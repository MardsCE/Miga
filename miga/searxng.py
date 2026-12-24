"""Runs SearXNG without Docker. With SEARXNG_URL somebody else does, and nothing here runs.

It is downloaded once from its authors and checked, and it runs unmodified in a process of its own (searxng_run.py), which only speaks
HTTP with this one. That process opens for the first search, or when an agent connects, and closes when nobody has searched for a while.

  python -m miga.searxng        downloads it, if it is not here yet, and says where it is
"""
import contextlib
import hashlib
import http.client
import io
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import home

HERE = Path(__file__).parent
URL = os.environ.get("SEARXNG_URL", "").rstrip("/")

# 2026.12.22, the same as the image in compose.yml. To change it: this, the image, the requirements in pyproject.toml, and the digest, which
# the error of `python -m miga.searxng` gives.
COMMIT = "3d7dbb6a3d56a70ee3126750a152168a9baca078"
SOURCE = f"https://github.com/searxng/searxng/archive/{COMMIT}.tar.gz"
DIGEST = "4fe5e83f7407afa6d700a22711c94394bc1a8da1d60b19012fd233a1820d10a9"
# A sixth of it is enough for our four engines: no other engines, translations, pictures or lists.
NEEDED = re.compile(r"""LICENSE|AUTHORS\.rst|searx/(?!data/|engines/|static/|translations/|infopage/.+/).+
                        |searx/engines/(__init__|brave|duckduckgo|google|yahoo|yandex)\.py
                        |searx/data/(\w+\.py|(engine_descriptions|engine_traits|external_bangs|locales|useragents|wikidata_units)\.json)""", re.X)
LARGEST = 100 << 20         # unpacked, in bytes; it has 25 MB

REST_S = 900                # closed after this long without a search; opening again takes about a second
START_S = 90                # the first time, on a slow machine, a lot has to be compiled
ANSWER_S = 5                # a healthy one says it is there in much less
LONGEST_WAIT_S = 60

# Straight to this machine, whatever proxy the system has.
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


class Unavailable(OSError):
    """It cannot run now. The text says why."""


def digest(files):
    """One for all of them, names included. GitHub does not promise that an archive is always the same, byte by byte; its files are."""
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(f"{name}\0{len(files[name])}\0".encode() + files[name])
    return h.hexdigest()


def unpack(archive):
    """{name: content} of the files it needs. Links and the like are not files, and nothing is written yet."""
    import tarfile
    files, size = {}, 0
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as t:
        for m in t:
            size += m.size
            if size > LARGEST:
                raise tarfile.TarError("too large")
            name = m.name.partition("/")[2]
            if m.isreg() and NEEDED.fullmatch(name):
                files[name] = t.extractfile(m).read()
    return files


def download():
    import httpx            # brings its own certificates: the Python of a Mac may find none
    r = httpx.get(SOURCE, follow_redirects=True, timeout=30)
    return r.raise_for_status().content


def install(download=download):
    """The folder where it is. It appears whole or not at all, and only if it is what we expect."""
    folder = home.SEARXNG / COMMIT
    if folder.is_dir():
        return folder
    import compileall
    try:
        files = unpack(download())
    except Exception as e:
        raise Unavailable(f"could not download it from {SOURCE}: {e!r}") from e
    if (found := digest(files)) != DIGEST:
        raise Unavailable(f"{SOURCE} is not what it was: its digest is {found}, not {DIGEST}")
    home.SEARXNG.mkdir(parents=True, exist_ok=True)
    new = Path(tempfile.mkdtemp(prefix="new-", dir=home.SEARXNG))
    try:
        for name, content in files.items():         # the digest covers the names too, so none leads elsewhere
            path = new / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        (new / "searx/static").mkdir()              # it wants the folder, not what was in it
        compileall.compile_dir(new, quiet=1)
        for wait in (.2, 1, 3, None):
            try:
                new.rename(folder)
                break
            except OSError:
                if folder.is_dir():         # somebody else was faster
                    break
                if wait is None:
                    raise
                time.sleep(wait)            # on Windows, an antivirus may still be reading it
    finally:
        shutil.rmtree(new, ignore_errors=True)
    return folder


class SearXNG:
    """One process at most, open while it is of use. If it ends on its own or stops answering, the next search opens another: at once the
    first time, and after a longer wait each time it happens again."""

    def __init__(self, url=URL, rest=REST_S, install=install):
        self.theirs, self.rest, self.install = url, rest, install
        self.lock = threading.Lock()        # held while it opens or closes, so there are never two
        self.process = self.url = self.temp = self.alarm = None
        self.busy, self.falls, self.not_before, self.over = 0, 0, 0.0, False
        # New at every start of Miga, but not each time it opens: with another one it throws away the cookies of the engines.
        self.secret = secrets.token_hex(32)

    def get(self, path, timeout=25):
        """The body of its answer."""
        if self.theirs:
            with urllib.request.urlopen(self.theirs + path, timeout=timeout) as r:
                return r.read()
        for again in (True, False):
            with self._open() as (process, url):
                try:
                    with LOCAL(url + path, timeout=timeout) as r:
                        body = r.read()
                    self.falls = 0
                    return body
                except urllib.error.HTTPError:
                    raise                   # it answers, after all
                except (OSError, http.client.HTTPException) as e:
                    if process.poll() is None and self._answers(url):
                        raise
                    with self.lock:
                        if self.process is process:         # of all who were waiting for it, one is enough
                            self._fell()
                    if isinstance(e, TimeoutError) or not again:        # it has already taken all the time there was
                        raise

    def wake(self):
        """Somebody may search soon."""
        def open_it():
            with contextlib.suppress(OSError), self._open():
                pass
        if not self.theirs and not self._running():
            threading.Thread(target=open_it, daemon=True).start()

    def close(self):
        with self.lock:
            self.over = True
            if self.alarm:
                self.alarm.cancel()
            if self.process:
                self._stop()
            if self.temp:
                shutil.rmtree(self.temp, ignore_errors=True)

    @contextlib.contextmanager
    def _open(self):
        with self.lock:
            if not self._running():
                self._start()
            with contextlib.suppress(OSError):
                os.utime(self.temp)         # in use: see tidy()
            self.busy += 1
            now = self.process, self.url
        try:
            yield now
        finally:
            with self.lock:
                self.busy -= 1
                if self.alarm:
                    self.alarm.cancel()
                if not self.over:
                    self.alarm = threading.Timer(self.rest, self._sleep)
                    self.alarm.daemon = True
                    self.alarm.start()

    def _sleep(self):
        with self.lock:
            if self.process and not self.busy and self.alarm is threading.current_thread():
                self._stop()

    def _running(self):
        return self.process is not None and self.process.poll() is None

    def _answers(self, url):
        try:
            with LOCAL(url + "/healthz", timeout=ANSWER_S):
                return True
        except (OSError, http.client.HTTPException):
            return False

    def _start(self):
        if self.process:            # it ended while nobody was looking
            self._fell()
        if self.over:
            raise Unavailable("Miga is closing")
        if (wait := self.not_before - time.monotonic()) > 0:
            raise Unavailable(f"it keeps failing; next try in {math.ceil(wait)} s")
        folder = self.install()
        if not self.temp:
            tidy()
            self.temp = Path(tempfile.mkdtemp(prefix="temp-", dir=home.SEARXNG))
        self.temp.mkdir(exist_ok=True)
        # What is set for another SearXNG is not for this one.
        env = {k: v for k, v in os.environ.items() if not k.startswith("SEARXNG_")} | {
            "SEARXNG_SETTINGS_PATH": str(HERE / "searxng.yml"), "SEARXNG_SECRET": self.secret, "TMPDIR": str(self.temp),
            "MALLOC_ARENA_MAX": "1"}        # with the C library of Linux, 8 MB less
        self.process = p = subprocess.Popen(
            [sys.executable, "-I", str(HERE / "searxng_run.py"), str(folder)], env=env, cwd=self.temp,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=standard_error(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))       # on Windows, no black window appears
        patience = threading.Timer(START_S, p.kill)
        patience.start()
        port, _, key = p.stdout.readline().decode().strip().partition(" ")     # empty if it ends
        patience.cancel()
        if not key:
            self._fell()
            raise Unavailable("it did not start; what it printed says why")
        self.url = f"http://127.0.0.1:{port}/{key}"

    def _fell(self):
        self._stop(0)
        self.falls += 1
        self.not_before = time.monotonic() + (min(2 ** self.falls, LONGEST_WAIT_S) if self.falls > 1 else 0)

    def _stop(self, patience=5):
        p, self.process = self.process, None
        p.stdin.close()             # it ends when it sees this
        try:
            p.wait(patience)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stdout.close()


def tidy():
    """Other versions, and what a Miga that ended abruptly left, go away. Not what another one is downloading or using now."""
    home.SEARXNG.mkdir(parents=True, exist_ok=True)
    for old in home.SEARXNG.iterdir():
        if old.name != COMMIT and old.stat().st_mtime < time.time() - 3600:
            shutil.rmtree(old, ignore_errors=True)


def standard_error():
    try:
        return sys.stderr.fileno()
    except (AttributeError, OSError, ValueError):       # a service may have none
        return subprocess.DEVNULL


if __name__ == "__main__":
    try:
        print(install())
    except Unavailable as e:
        raise SystemExit(f"SearXNG: {e}") from None
