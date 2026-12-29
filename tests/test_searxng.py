"""SearXNG without Docker: it is downloaded whole or not at all, there is one at most, and it never outlives Miga.

Nothing here needs the network. The last class starts the real one, if `python -m miga.searxng` has downloaded it, and cuts its way out."""
import asyncio
import contextlib
import http.client
import http.server
import importlib.util
import io
import json
import os
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from miga import __main__, home, searxng_run
from miga import searxng as x

REAL = home.SEARXNG / x.COMMIT
FAKE = '''
import json, os, signal, sqlite3, sys, time
if os.path.exists(os.path.join(os.path.dirname(__file__), "broken")): sys.exit("broken")
if os.path.exists(slow := os.path.join(os.path.dirname(__file__), "slow")):
    open(slow, "w").write(str(os.getpid())); time.sleep(2)
opened = []
sys.addaudithook(lambda event, args: event == "open" and opened.append(os.path.basename(str(args[0]))))
hung = False
def app(environ, start_response):
    global hung
    path, _, seconds = environ["PATH_INFO"][1:].partition("/")
    if path == "crash": os._exit(3)
    if path == "hang": hung = True
    while hung: time.sleep(.1)
    if path == "nap": time.sleep(float(seconds))
    start_response("404 Not Found" if path == "missing" else "200 OK", [("Content-Type", "application/json")])
    db = sqlite3.Connection("notes.db")
    said = {"pid": os.getpid(), "env": dict(os.environ), "sync": db.execute("PRAGMA synchronous").fetchone()[0], "cwd": os.getcwd(), "stdin": sys.stdin.read(), "opened": opened}
    db.close()
    return [json.dumps(said).encode()]
print("this is not the port")
'''


def alive(pid):
    if sys.platform != "win32":
        with contextlib.suppress(ChildProcessError):
            os.waitpid(pid, os.WNOHANG)
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    if not (h := ctypes.c_void_p(k.OpenProcess(0x100000, False, pid))).value:      # SYNCHRONIZE
        return False
    try:
        return k.WaitForSingleObject(h, 0) != 0
    finally:
        k.CloseHandle(h)


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        p = mock.patch.object(home, "SEARXNG", self.home / "searxng")
        p.start()
        self.addCleanup(p.stop)

    def until(self, ready, seconds=15):
        end = time.monotonic() + seconds
        while not ready():
            self.assertLess(time.monotonic(), end, "it never happened")
            time.sleep(.02)


class Download(Base):
    WANTED = {"LICENSE": b"AGPL", "searx/webapp.py": b"app = 1\n", "searx/engines/yahoo.py": b"", "searx/data/__init__.py": b""}

    def archive(self, files, links=()):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as t:
            for name, content in files.items():
                m = tarfile.TarInfo(name)
                m.size = len(content)
                t.addfile(m, io.BytesIO(content))
            for name in links:
                m = tarfile.TarInfo(name)
                m.type, m.linkname = tarfile.SYMTYPE, "/etc/passwd"
                t.addfile(m)
        return out.getvalue()

    def good(self):
        return self.archive({f"searxng-1/{n}": c for n, c in self.WANTED.items()} | {
            "searxng-1/searx/engines/bing.py": b"no", "searxng-1/searx/static/a.js": b"no", "searxng-1/client/a.ts": b"no", "searxng-1/searx/data/ahmia_blacklist.txt": b"no"},
            links=["searxng-1/searx/link.py"])

    def install(self, archive, expected=None):
        with mock.patch.object(x, "DIGEST", expected or x.digest(self.WANTED)):
            return x.install(lambda: archive)

    def left(self):
        return [p.name for p in home.SEARXNG.iterdir()] if home.SEARXNG.exists() else []

    def test_only_what_it_needs_and_only_once(self):
        folder = self.install(self.good())
        self.assertEqual((folder, self.left()), (home.SEARXNG / x.COMMIT, [x.COMMIT]))
        found = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file() and p.suffix != ".pyc"}
        self.assertEqual(found, self.WANTED)
        self.assertTrue(list(folder.rglob("webapp.*.pyc")), "compiled now, not in the first search")
        self.assertTrue((folder / "searx/static").is_dir())
        self.assertEqual(self.install(None), folder)            # it does not even look at what it is given

    def test_anything_else_leaves_nothing_behind(self):
        good = self.good()
        for why, archive in {
            "cut": good[:-40], "not an archive": b"<html>", "a file changed": self.archive({f"searxng-1/{n}": c + b"#" for n, c in self.WANTED.items()}),
            "a file more": self.archive({f"searxng-1/{n}": c for n, c in (self.WANTED | {"searx/x.py": b""}).items()}),
            "it leaves the folder": self.archive({f"searxng-1/{n}": c for n, c in (self.WANTED | {"searx/../../../evil.py": b""}).items()}),
        }.items():
            with self.subTest(why), self.assertRaises(x.Unavailable):
                self.install(archive)
            self.assertEqual(self.left(), [])
        with mock.patch.object(x, "LARGEST", 5), self.assertRaisesRegex(x.Unavailable, "too large"):
            self.install(good)
        with self.assertRaisesRegex(x.Unavailable, "could not download"):
            x.install(mock.Mock(side_effect=OSError("no network")))

    def test_a_disk_that_fills_up_leaves_no_half_copy(self):
        with mock.patch("compileall.compile_dir", side_effect=OSError("no space")), self.assertRaises(OSError):
            self.install(self.good())
        self.assertEqual(self.left(), [])

    def test_two_at_the_same_time(self):
        good, both = self.good(), threading.Barrier(2)
        with mock.patch.object(x, "DIGEST", x.digest(self.WANTED)), ThreadPoolExecutor(2) as pool:
            a, b = pool.map(lambda _: x.install(lambda: (both.wait(10), good)[1]), range(2))
        self.assertEqual((a, self.left()), (b, [x.COMMIT]))

    def test_the_digest_covers_names_and_where_each_one_ends(self):
        different = [{"a": b"bc"}, {"ab": b"c"}, {"a": b"b", "c": b""}, {"a": b"", "b": b"c"}]
        self.assertEqual(len({x.digest(f) for f in different}), 4)
        self.assertEqual(x.digest({"a": b"1", "b": b"2"}), x.digest({"b": b"2", "a": b"1"}))

    def test_an_antivirus_that_is_still_reading_it_is_waited_for(self):
        rename, busy = Path.rename, [PermissionError(), PermissionError()]

        def slow(old, new):
            if busy:
                raise busy.pop()
            return rename(old, new)
        with mock.patch.object(Path, "rename", slow), mock.patch.object(x.time, "sleep") as sleep:
            folder = self.install(self.good())
        self.assertEqual((folder.is_dir(), sleep.call_count, self.left()), (True, 2, [x.COMMIT]))

    def test_what_others_left_goes_away_but_not_what_is_in_use(self):
        for name, age in {"new-1": 7200, "new-2": 0, x.COMMIT: 7200, "temp-1": 7200, "temp-2": 0}.items():
            (home.SEARXNG / name).mkdir(parents=True)
            os.utime(home.SEARXNG / name, (time.time() - age,) * 2)
        x.tidy()
        self.assertEqual(sorted(self.left()), sorted([x.COMMIT, "new-2", "temp-2"]))


@unittest.skipUnless(importlib.util.find_spec("werkzeug"), "needs the extra `searxng`")
class Running(Base):
    def setUp(self):
        super().setUp()
        self.source = self.home / "source"
        (self.source / "searx").mkdir(parents=True)
        (self.source / "searx/__init__.py").touch()
        (self.source / "searx/webapp.py").write_text(FAKE)

    def make(self, rest=60):
        s = x.SearXNG("", rest, lambda: self.source)
        self.addCleanup(s.close)
        return s

    def ask(self, s, path="/", **k):
        return json.loads(s.get(path, **k))

    def test_there_is_only_one_however_many_ask(self):
        s = self.make()
        with ThreadPoolExecutor(8) as pool:
            pids = {d["pid"] for d in pool.map(lambda _: self.ask(s), range(16))}
        self.assertEqual(len(pids), 1)
        s.close()
        self.assertFalse(alive(pids.pop()))
        with self.assertRaisesRegex(x.Unavailable, "closing"):      # a search that was on its way does not open it again
            s.get("/")

    def test_what_it_is_given(self):
        s = self.make()
        with mock.patch.dict(os.environ, {"SEARXNG_DEBUG": "1", "SEARXNG_SECRET": "known", "http_proxy": "http://127.0.0.1:9", "PYTHONPATH": "/nowhere"}):
            d = self.ask(s)
        env = d["env"]
        self.assertNotIn("SEARXNG_DEBUG", env)
        self.assertTrue(Path(env["SEARXNG_SETTINGS_PATH"]).is_file())
        temp = Path(env["TMPDIR"])
        self.assertEqual((temp.parent, temp), (home.SEARXNG, Path(d["cwd"])))
        self.assertGreaterEqual(len(env["SEARXNG_SECRET"]), 32)
        another = self.ask(self.make())["env"]                      # new at every start of Miga, and one does not touch what is another's
        self.assertNotIn(another["SEARXNG_SECRET"], env["SEARXNG_SECRET"])
        self.assertNotEqual(another["TMPDIR"], env["TMPDIR"])
        self.assertTrue(temp.exists())
        self.assertEqual((d["sync"], d["stdin"]), (0, ""))          # it does not wait for the disk, nor for a keyboard
        self.assertRegex(" ".join(d["opened"]), r"\b_wrapper\S*\.(so|pyd|dylib)\b")      # and has read what the first search needs
        s.close()
        self.assertFalse(temp.exists())

    def test_its_notes_show_that_they_are_in_use_and_may_be_lost_when_they_are_not(self):
        s = self.make()
        temp = Path(self.ask(s)["env"]["TMPDIR"])
        os.utime(temp, (0, 0))
        s.get("/")
        self.assertGreater(temp.stat().st_mtime, time.time() - 60)
        s._stop()
        for old in temp.iterdir():
            old.unlink()
        temp.rmdir()
        self.assertEqual(self.ask(s)["env"]["TMPDIR"], str(temp))

    def test_only_who_has_the_key_gets_an_answer(self):
        s = self.make()
        s.get("/")
        place, key = s.url.rsplit("/", 1)
        for path in ("/", "/config", "/search?q=x", f"/{key[:-1]}/", "/%C3%B1/", f"/x/../{key}x/"):
            with self.subTest(path), self.assertRaises(urllib.error.HTTPError) as e:
                x.home.ask(place + path, timeout=10)
            self.assertEqual((e.exception.code, e.exception.read()), (403, b""))
            e.exception.close()
        port = int(place.rsplit(":", 1)[1])
        with contextlib.suppress(OSError), socket.create_connection((socket.gethostbyname(socket.gethostname()), port), timeout=1) as c:
            self.assertTrue(c.getpeername()[0].startswith("127."), "another machine could reach it")

    def test_it_closes_when_nobody_searches_and_opens_for_the_next_one(self):
        s = self.make(rest=.3)
        first = self.ask(s)
        self.until(lambda: not alive(first["pid"]))
        second = self.ask(s)
        self.assertNotEqual(first["pid"], second["pid"])
        self.assertEqual(first["env"]["SEARXNG_SECRET"], second["env"]["SEARXNG_SECRET"])       # or it would throw away the cookies
        self.assertEqual(self.ask(s, "/nap/.8")["pid"], self.ask(s)["pid"])                     # and never while it works

    def test_it_opens_when_somebody_may_search_soon(self):
        s = self.make()
        s.wake()
        self.until(lambda: s.url)
        pid = s.process.pid
        s.wake()
        self.ask(s)
        self.assertEqual((s.process.pid, s.falls), (pid, 0))

    def test_it_opens_while_the_service_loads(self):
        order = mock.Mock()
        with mock.patch.object(x, "SearXNG", order.SearXNG), mock.patch("miga.server.main", order.main), \
                mock.patch("miga.process.one_heap", order.one_heap), mock.patch.object(home, "load"), mock.patch.object(home, "DATA", self.home / "data"), mock.patch.dict(os.environ):
            os.environ.pop("SEARXNG_URL", None)
            __main__.serve(watched=True)
        self.assertEqual(order.mock_calls, [mock.call.one_heap(), mock.call.SearXNG(), mock.call.SearXNG().wake(), mock.call.main(order.SearXNG.return_value)])

    def test_if_it_dies_the_same_search_opens_another(self):
        s = self.make()
        pid = self.ask(s)["pid"]
        s.process.kill()
        s.process.wait()
        self.assertNotEqual(self.ask(s)["pid"], pid)
        with ThreadPoolExecutor(3) as pool:         # and also halfway, for all who were waiting
            waiting = [pool.submit(self.ask, s, "/nap/.6") for _ in range(3)]
            time.sleep(.3)
            s.process.kill()
            self.assertEqual(len({w.result()["pid"] for w in waiting}), 1)
        self.assertEqual(s.falls, 0)

    def test_if_it_keeps_dying_each_wait_is_longer(self):
        s = self.make()
        with self.assertRaises((OSError, http.client.HTTPException)):
            s.get("/crash")
        self.assertEqual(s.falls, 2)        # once more at once, and that was enough
        for wait in (4, 8, 16, 32, 60, 60):
            self.assertAlmostEqual(s.not_before - time.monotonic(), wait, delta=1)
            with mock.patch.object(x.subprocess, "Popen") as opened, self.assertRaisesRegex(x.Unavailable, f"next try in {wait} s"):
                s.get("/")
            opened.assert_not_called()
            with s.lock:
                s.not_before = 0
            (self.source / "searx/broken").touch()
            with mock.patch.object(x, "standard_error", lambda: subprocess.DEVNULL), self.assertRaisesRegex(x.Unavailable, "did not start"):
                s.get("/")
        (self.source / "searx/broken").unlink()
        s.not_before = 0
        self.ask(s)
        self.assertEqual(s.falls, 0)

    def test_one_that_stops_answering_is_replaced(self):
        s = self.make()
        pid = self.ask(s)["pid"]
        with mock.patch.object(x, "ANSWER_S", .3), self.assertRaises(OSError):
            s.get("/hang", timeout=.3)
        end = time.monotonic() + 10         # on Windows it goes with its parent, a moment later
        while alive(pid) and time.monotonic() < end:
            time.sleep(.05)
        self.assertFalse(alive(pid))
        self.assertNotEqual(self.ask(s)["pid"], pid)

    def test_a_slow_answer_or_an_error_is_no_reason_to_replace_it(self):
        s = self.make()
        pid = self.ask(s)["pid"]
        with self.assertRaises(OSError):
            s.get("/nap/1", timeout=.2)
        with self.assertRaises(urllib.error.HTTPError) as e:
            s.get("/missing")
        e.exception.close()
        self.assertEqual(self.ask(s)["pid"], pid)

    def run_miga(self, then):
        code = f"""if 1:
            import os, sys, time
            from pathlib import Path
            from miga import home, searxng
            home.SEARXNG = Path({str(self.home / "searxng")!r})
            s = searxng.SearXNG("", 60, lambda: Path({str(self.source)!r}))
            {then}
            time.sleep(60)"""
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, cwd=Path(__file__).parent.parent)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def test_it_does_not_outlive_miga_however_miga_ends(self):
        p = self.run_miga("import json; print(json.loads(s.get('/'))['pid'], flush=True)")
        pid = int(p.stdout.readline())
        self.assertTrue(alive(pid))
        p.kill()            # SIGKILL, or TerminateProcess on Windows: Miga cannot do anything about it
        self.until(lambda: not alive(pid))

    def test_nor_if_miga_ends_while_it_opens(self):
        slow = self.source / "searx/slow"
        slow.touch()
        p = self.run_miga("s.wake()")
        self.until(lambda: slow.read_text().isdigit())
        pid = int(slow.read_text())
        p.kill()
        self.until(lambda: not alive(pid))

    @unittest.skipIf(sys.platform == "win32", "there, a process without a console does not get it")
    def test_ctrl_c_is_for_miga_to_decide(self):
        s = self.make()
        pid = self.ask(s)["pid"]
        os.kill(pid, signal.SIGINT)
        time.sleep(.2)
        self.assertEqual(self.ask(s)["pid"], pid)


@unittest.skipUnless(importlib.util.find_spec("curl_cffi"), "needs the extra `searxng`")
class Connections(unittest.IsolatedAsyncioTestCase):
    async def test_a_connection_that_the_engine_closed_is_not_a_failure_of_the_engine(self):
        import h2.config
        import h2.connection
        import h2.events
        from curl_cffi import AsyncSession, CurlHttpVersion, CurlOpt
        from curl_cffi.requests.exceptions import ConnectionError as Gone
        from curl_cffi.requests.exceptions import HTTPError, Timeout
        closed = []

        class Client(AsyncSession):             # as SearXNG has it
            async def aclose(self): closed.append(self)
        asked, hangs_up, silent, stays, rested, out = [], None, False, False, 0, ["192.0.2.7", None]

        class Engine(asyncio.Protocol):         # it closes when nobody asks, as Yahoo does: without a word in HTTP/2
            def connection_made(self, tr):
                self.tr, self.h = tr, h2.connection.H2Connection(h2.config.H2Configuration(client_side=False))
                self.h.initiate_connection()
                tr.write(self.h.data_to_send())

            def data_received(self, data):
                for e in self.h.receive_data(data):
                    if isinstance(e, h2.events.StreamEnded):
                        asked.append(e.stream_id)
                        if silent:
                            return
                        if hangs_up is not None:
                            return asyncio.get_running_loop().call_later(hangs_up, self.tr.close)
                        self.h.send_headers(e.stream_id, [(":status", "200")])
                        self.h.send_data(e.stream_id, b"ok", end_stream=True)
                        if not stays:
                            asyncio.get_running_loop().call_later(.05, self.tr.close)
                self.tr.write(self.h.data_to_send())
        server = await asyncio.get_running_loop().create_server(Engine, "127.0.0.1", 0)
        self.addCleanup(server.close)
        place = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        with (mock.patch.multiple(AsyncSession, __init__=AsyncSession.__init__, request=AsyncSession.request),
              mock.patch.multiple(searxng_run, slept=lambda: rested, way_out=lambda: out, READ_S=.02)):         # a busy Mac took more than the 4 ms, 2 times of 800
            searxng_run.keep_connections()
            async with Client(http_version=CurlHttpVersion.V2_PRIOR_KNOWLEDGE, trust_env=False, curl_options={CurlOpt.MAXAGE_CONN: 7}) as s:
                self.assertEqual((s.curl_options[CurlOpt.MAXAGE_CONN], s.curl_options[CurlOpt.TCP_KEEPALIVE]), (7, 1))      # what SearXNG asks for wins
                for _ in range(3):
                    try:
                        got = await s.get(place, timeout=5)
                    except Gone:                    # a Mac may hear it as a refusal: then it is SearXNG that asks again, with a new client
                        got = await s.get(place, timeout=5)
                    self.assertEqual(got.text, "ok")
                    await asyncio.sleep(.15)
                self.assertEqual(len(asked), 3)
                hangs_up = 0                        # but one that hangs up on a new connection is not asked twice
                with self.assertRaises((HTTPError, Gone)):
                    await s.get(place, timeout=5)
                self.assertEqual(len(asked), 4)
                hangs_up, stays = None, True
                await s.get(place, timeout=5)
                hangs_up = .03                      # nor one that had the time to read the question, though the connection was an old one
                with self.assertRaises((HTTPError, Gone)):
                    await s.get(place, timeout=5)
                self.assertEqual(len(asked), 6)
                hangs_up = None
                await s.get(place, timeout=5)
                self.assertFalse(closed)
                silent = True                       # an old one where nothing comes back may be dead: SearXNG opens another client when this one is closed
                with self.assertRaises(Timeout):
                    await s.get(place, timeout=.2)
                self.assertEqual((len(asked), len(closed)), (8, 1))
                # After a sleep, or on another network, it is dead for sure: nothing is asked with it. SearXNG asks again with another client.
                silent = False
                for change in "slept", "moved":
                    async with Client(http_version=CurlHttpVersion.V2_PRIOR_KNOWLEDGE, trust_env=False) as s:
                        await s.get(place, timeout=5)
                        rested += 1             # a second is not a sleep
                        await s.get(place, timeout=5)
                        before = len(asked)
                        rested, out = (rested + 60, out) if change == "slept" else (rested, ["192.0.2.8", None])
                        with self.assertRaises(Gone):
                            await s.get(place, timeout=5)
                        self.assertEqual(len(asked), before)

    def test_the_clocks_and_the_addresses_of_this_system(self):
        before, out = searxng_run.slept(), [*searxng_run.way_out()]
        time.sleep(.3)
        self.assertAlmostEqual(searxng_run.slept(), before, delta=.1)
        self.assertGreater(before, -.1)
        self.assertEqual((len(out), [*searxng_run.way_out()]), (2, out))


class SomebodyElses(unittest.TestCase):
    def test_with_an_address_nothing_is_opened(self):
        class Theirs(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(self.path.encode())

            def log_message(self, *a): pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Theirs)
        threading.Thread(target=server.serve_forever, args=(.05,)).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        s = x.SearXNG(f"http://127.0.0.1:{server.server_port}", install=mock.Mock(side_effect=AssertionError))
        s.wake()
        self.assertEqual(s.get("/search?q=x"), b"/search?q=x")
        s.close()
        self.assertIsNone(s.process)


@unittest.skipUnless(REAL.is_dir() and importlib.util.find_spec("werkzeug"), "`python -m miga.searxng` downloads it")
class Real(Base):
    def test_it_loads_our_engines_and_talks_to_nobody_else(self):
        asked = []

        class Wall(http.server.BaseHTTPRequestHandler):         # its only way out: a proxy that refuses everything
            def do_CONNECT(self):
                asked.append(self.path)
                self.send_error(502)

            def log_message(self, *a): pass
        wall = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Wall)
        threading.Thread(target=wall.serve_forever, args=(.05,)).start()
        self.addCleanup(wall.server_close)
        self.addCleanup(wall.shutdown)
        s = x.SearXNG("", 60, lambda: REAL)
        self.addCleanup(s.close)
        with mock.patch.dict(os.environ, {"ALL_PROXY": f"http://127.0.0.1:{wall.server_port}"}):
            engines = {e["name"] for e in json.loads(s.get("/config", timeout=60))["engines"]}
        self.assertEqual(engines, {"yahoo", "yandex", "duckduckgo", "brave"})
        self.assertEqual(asked, [])                 # opening it tells nobody
        for name in sorted(engines):
            d = json.loads(s.get(f"/search?q=10+km+in+mi&format=json&engines={name}"))
            self.assertEqual([n for n, _ in d["unresponsive_engines"]], [name], d)
            self.assertIn("6.2", str(d["answers"]))
        self.assertEqual(set(asked), {"search.yahoo.com:443", "yandex.com:443", "html.duckduckgo.com:443", "search.brave.com:443"})

    def test_its_settings_are_the_same_with_the_fast_reader(self):
        import yaml
        for file in REAL / "searx/settings.yml", Path(x.__file__).with_name("searxng.yml"):
            text = file.read_text(encoding="utf-8")
            self.assertEqual(repr(yaml.load(text, yaml.CSafeLoader)), repr(yaml.load(text, yaml.SafeLoader)))


if __name__ == "__main__":
    unittest.main()
