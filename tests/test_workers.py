"""The processes that parse pages: closed while nobody reads, and ready when a page arrives."""
import asyncio
import ctypes
import multiprocessing
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from multiprocessing import util
from pathlib import Path
from unittest import mock

from miga import process
from miga import workers as w
from tests.processes import alive, crash, hang_hard, hoard, nap
from tests.test_reader import PAGE, reader, reply


class Rest(unittest.IsolatedAsyncioTestCase):
    def make(self, n, rest):
        x = w.Workers(n, rest)
        self.addCleanup(x.close)
        return x

    async def until(self, ready, seconds=10):
        for _ in range(int(seconds * 20)):
            if ready():
                return True
            await asyncio.sleep(.05)
        return False

    async def test_the_processes_close_when_nobody_reads_and_come_back(self):
        x = self.make(2, rest=.3)
        await x.warm()
        pids = [await x.run(os.getpid, timeout=10) for _ in range(2)]
        self.assertTrue(all(map(alive, pids)))
        self.assertTrue(await self.until(lambda: not any(map(alive, pids))), "still open")
        self.assertEqual(await x.run(abs, -3, timeout=10), 3)

    async def test_nobody_is_closed_while_working(self):
        x = self.make(2, rest=.1)
        self.assertEqual(await x.run(nap, .8, timeout=10), "done")
        with x.expecting():                 # nor while a page is on its way
            await x.run(abs, 0, timeout=10)
            pid = await x.run(os.getpid, timeout=10)
            await asyncio.sleep(.5)
            self.assertTrue(alive(pid))
        self.assertTrue(await self.until(lambda: not alive(pid)))

    async def test_opening_and_closing_at_the_same_time(self):
        x = self.make(3, rest=0)            # they close as soon as they finish
        for i in range(15):
            self.assertEqual(await asyncio.gather(*(x.run(abs, -n, timeout=10) for n in range(5))), list(range(5)))
            await asyncio.sleep(i / 300)

    async def test_closing_does_not_wait_for_the_processes_of_somebody_else(self):
        busy, x = self.make(1, rest=60), self.make(1, rest=0)
        await busy.run(abs, 0, timeout=10)
        for i in range(3):
            self.assertEqual(await asyncio.wait_for(x.run(abs, -i, timeout=10), 10), i)
            await self.until(lambda: x.slots == [None])
            await asyncio.sleep(.1)
        self.assertEqual(await busy.run(abs, -1, timeout=10), 1)

    def empty_the_folder(self):
        shutil.rmtree(util.get_temp_dir())
        self.addCleanup(os.makedirs, util.get_temp_dir(), exist_ok=True)    # Python deletes it at the end, and complains if it is gone

    async def test_the_system_empties_the_temporary_folder(self):
        # macOS and Linux do it with what nobody has used for days, and the process that the others are copied from needs it.
        x = self.make(1, rest=.1)
        await x.warm()
        await self.until(lambda: x.slots == [None] and not multiprocessing.active_children())
        await asyncio.sleep(.3)
        self.empty_the_folder()
        self.assertEqual(await x.run(abs, -3, timeout=10), 3)

    async def test_the_system_empties_it_while_they_are_open(self):
        if not w.COPIED:
            self.skipTest("only the process that the others are copied from uses that folder")
        x = self.make(1, rest=60)
        await x.warm()
        self.empty_the_folder()
        for p in x._opened():
            p.end()
        x._close([])
        self.assertEqual(await x.run(abs, -3, timeout=10), 3)

    async def test_the_system_empties_it_while_somebody_else_reads(self):
        if not w.COPIED:
            self.skipTest("only the process that the others are copied from uses that folder")
        busy, x = self.make(1, rest=60), self.make(1, rest=60)
        await busy.run(abs, 0, timeout=10)
        self.empty_the_folder()
        self.assertEqual(await x.run(abs, -3, timeout=10), 3)
        self.assertEqual(await busy.run(abs, -4, timeout=10), 4)

    async def test_only_as_many_as_needed_are_opened(self):
        x = self.make(4, rest=60)
        opened = lambda: sum(p is not None for p in x.slots)    # noqa: E731
        with x.expecting():
            self.assertEqual(opened(), 1)
            with x.expecting():
                self.assertEqual(opened(), 2)
        for _ in range(3):
            with x.expecting():
                await x.run(abs, 0, timeout=10)
        self.assertEqual(opened(), 2)

    async def test_a_read_that_is_dropped_while_its_process_opens_loses_nothing(self):
        x = self.make(1, rest=60)
        call = asyncio.create_task(x.run(abs, 0, timeout=10))
        await asyncio.sleep(0.01)
        call.cancel()
        await asyncio.gather(call, return_exceptions=True)
        self.assertEqual(await x.run(abs, -2, timeout=10), 2)

    async def test_closing_while_one_opens_does_not_leave_it_behind(self):
        x, made, closed, ready = self.make(1, rest=60), [], threading.Event(), w.Process.ready

        def slowly(process):
            made.append(process.process.pid)
            closed.wait(10)
            ready(process)
        with mock.patch.object(w.Process, "ready", slowly):
            opening = x._open(0)
            await self.until(lambda: made)
            x.close()
            closed.set()
            await opening
        self.assertTrue(await self.until(lambda: not alive(made[0]), 5))

    async def test_the_reader_opens_them_while_the_page_downloads(self):
        seen = []

        def answer(q):
            seen.append(sum(p is not None for p in rd.workers.slots))
            return reply(PAGE)
        rd = reader(answer)
        self.addAsyncCleanup(rd.close)
        self.assertIn("Rosenblatt", (await rd.read("https://x.test/"))["content"])
        self.assertEqual(seen, [1])


@unittest.skipUnless(w.COPIED, "here it is the only way, so the tests above already use it")
class RestAsOnWindows(Rest):
    """The same, with processes that load everything by themselves."""

    def setUp(self):
        self.enterContext(mock.patch.object(w, "COPIED", False))


class Bounds(unittest.IsolatedAsyncioTestCase):
    """What a hostile page can do: take the memory, never end, or bring its process down. It only harms itself."""

    async def asyncSetUp(self):
        self.x = w.Workers(2)
        self.addCleanup(self.x.close)
        await self.x.warm()

    @unittest.skipIf(sys.platform == "darwin" and int(platform.mac_ver()[0].split(".")[0]) < 12, "macOS 11 accepts the limit and does not apply it")
    async def test_memory(self):
        got = await self.x.run(hoard, 4000, timeout=30)
        most = process.MEMORY >> 20
        self.assertTrue(200 < got <= (2 * most if sys.platform == "darwin" else most), got)     # on a Mac it is not exact: see process.reserved

    async def test_the_limit_leaves_room_for_a_large_page(self):
        page = f"<html><body><article>{'<p>Some <b>words</b> in a paragraph, and <a href=/x>a link</a> after them.</p>' * 13_000}</article></body></html>".encode()
        d = await self.x.run(process.extract, page, "text/html", "https://x.test/", timeout=60)
        self.assertGreater(len(d["text"]), 400_000)

    async def test_time(self):
        before = [s.result().process.pid for s in self.x.slots]
        other = asyncio.create_task(self.x.run(nap, 2, timeout=10))
        t = time.monotonic()
        with self.assertRaises(TimeoutError):
            await self.x.run(hang_hard, timeout=1)
        self.assertLess(time.monotonic() - t, 1.9)
        self.assertEqual(await other, "done")
        await asyncio.sleep(.2)
        self.assertEqual([alive(p) for p in before].count(True), 1)
        self.assertEqual(await self.x.run(abs, -1, timeout=10), 1)

    async def test_a_crash(self):
        t = time.monotonic()
        with self.assertRaisesRegex(process.NotParsed, "ended"):
            await self.x.run(crash, timeout=20)
        self.assertLess(time.monotonic() - t, 10)       # Windows would take its time to report it
        self.assertEqual(await asyncio.gather(*(self.x.run(abs, -n, timeout=10) for n in range(4))), [0, 1, 2, 3])

    async def test_a_process_that_somebody_ended_is_not_given_a_page(self):
        for s in self.x.slots:
            s.result().kill()
            s.result().process.join()
        self.assertEqual(await asyncio.gather(*(self.x.run(abs, -n, timeout=10) for n in range(4))), [0, 1, 2, 3])

    async def test_what_goes_wrong_is_told_by_its_name(self):
        for args, kind, message in ((("%PDF-1.4 nothing".encode(), "application/pdf", ""), process.NotParsed, "Pdf"), ((b"", "text/html", ""), ValueError, "HTML")):
            with self.assertRaisesRegex(kind, message):
                await self.x.run(process.extract, *args, timeout=20)

    async def test_every_so_often_a_process_is_replaced(self):
        x = w.Workers(1)
        self.addCleanup(x.close)
        with mock.patch.object(w, "PAGES", 3):
            pids = [await x.run(os.getpid, timeout=20) for _ in range(7)]
        self.assertEqual([len(set(pids[i:i + 3])) for i in (0, 3)] + [len(set(pids))], [1, 1, 3])

    @unittest.skipIf(sys.platform == "win32", "there, a Ctrl+C cannot be sent to one process")
    async def test_ctrl_c_is_for_the_service(self):
        pid = await self.x.run(os.getpid, timeout=10)
        os.kill(pid, signal.SIGINT)
        await asyncio.sleep(.2)
        self.assertTrue(alive(pid))


class Alone(unittest.TestCase):
    """When the service is gone, however it went, so are its processes."""
    SERVICE = """if 1:
        import asyncio, multiprocessing, os, sys
        from miga import workers
        from tests.processes import hang_hard
        async def main():
            workers.COPIED = workers.COPIED and sys.argv[1] == "copied"
            x = workers.Workers(3)
            await x.warm()
            pids = [t.result().process.pid for t in x.slots]
            if sys.platform != "win32":
                from multiprocessing import forkserver, resource_tracker
                pids += filter(None, (forkserver._forkserver._forkserver_pid, resource_tracker._resource_tracker._pid))
            asyncio.create_task(x.run(hang_hard, timeout=2))
            await asyncio.sleep(.3)
            print(*pids, flush=True)
            await asyncio.sleep(0 if sys.argv[2] == "ends" else 60)
            x.close()
        asyncio.run(main())"""

    def leave(self, *how):
        with subprocess.Popen([sys.executable, "-W", "ignore", "-c", self.SERVICE, *how], stdout=subprocess.PIPE, text=True) as service:
            pids = [int(p) for p in service.stdout.readline().split()]
            self.assertGreaterEqual(len(pids), 3)
            if how[1] == "killed":
                self.assertTrue(all(map(alive, pids)))
                service.kill()
            service.wait(20)
        end = time.monotonic() + 2 + process.LATE_S + 5
        while (left := [p for p in pids if alive(p)]) and time.monotonic() < end:
            time.sleep(.1)
        self.assertEqual(left, [])

    def test_it_was_killed(self):
        self.leave("copied", "killed")

    @unittest.skipUnless(w.COPIED, "the test above does this here")
    def test_it_was_killed_and_every_process_loads_everything(self):
        self.leave("each", "killed")

    def test_it_ended(self):
        self.leave("copied", "ends")


class OtherSystems(unittest.TestCase):
    """What can be checked from any of them."""

    def test_nothing_that_windows_lacks_is_loaded(self):
        code = ("import sys; sys.modules.update(dict.fromkeys(['resource', 'multiprocessing.forkserver'])); "
                "import miga.server, miga.stdio, miga.extract; print('fine')")
        self.assertEqual(subprocess.check_output([sys.executable, "-W", "ignore", "-c", code], text=True).strip(), "fine")

    def test_the_limits_of_a_windows_job(self):
        q, d, size = ctypes.c_uint64, ctypes.c_uint32, ctypes.c_uint64

        class Limits(ctypes.Structure):         # JOBOBJECT_EXTENDED_LIMIT_INFORMATION in winnt.h, for 64 bits
            _fields_ = [("process_time", q), ("job_time", q), ("flags", d), ("least", size), ("most", size), ("processes", d), ("affinity", size),
                        ("priority", d), ("scheduling", d), ("io", q * 6), ("process_memory", size), ("job_memory", size), ("peak_process", size), ("peak_job", size)]
        self.assertEqual(process.job_limits(0x2108, 5 << 30, 1), bytes(Limits(flags=0x2108, process_memory=5 << 30, processes=1)))

    def test_what_a_mac_has_reserved(self):
        """macOS refuses a limit below what the process has, and Python says it with a ValueError."""
        for used in (1 << 20, 700 << 20, 420 << 30, 5 << 40):
            def setrlimit(_, limits):
                if limits[0] < used:
                    raise ValueError("current limit exceeds maximum limit")
            found = process.reserved(mock.Mock(setrlimit=setrlimit, getrlimit=lambda _: (-1, -1)))
            self.assertTrue(used <= found <= used + (32 << 20), (used, found))

    def test_a_folder_with_spaces_and_accents(self):
        with tempfile.TemporaryDirectory() as t:
            home = Path(t, "Peña García 日本", "with spaces")
            shutil.copytree(Path(w.__file__).parent, home / "miga", ignore=shutil.ignore_patterns("__pycache__"))
            (home / "tmp").mkdir()
            (home / "main.py").write_text("""if __name__ == "__main__":
                import asyncio, os
                from miga import search, workers
                from miga.process import extract
                async def main():
                    cache = search.Cache(os.path.join(os.environ["DATA_DIR"], "cache.db"), "pages", 60)
                    x = workers.Workers(1)
                    cache.put("ñ", await x.run(extract, "Año nuevo ".encode() * 20, "text/plain", "", timeout=30))
                    print(ascii(cache.get("ñ")["text"][:9]))
                    x.close(); cache.close()
                asyncio.run(main())""", encoding="utf-8")
            env = os.environ | {"DATA_DIR": str(home), "TMPDIR": str(home / "tmp")}
            out = subprocess.run([sys.executable, "-W", "ignore", "main.py"], cwd=home, env=env, capture_output=True, text=True, errors="replace", timeout=60)
            self.assertEqual((out.stdout.strip(), out.stderr), (ascii("Año nuevo"), ""))


class Weight(unittest.TestCase):
    def test_the_server_does_not_load_the_parsers_nor_what_only_the_tests_use(self):
        code = "import sys, miga.server; print([m for m in ('lxml', 'trafilatura', 'pypdf', 'mcp', 'pydantic') if m in sys.modules])"
        self.assertEqual(subprocess.check_output([sys.executable, "-c", code], text=True).strip(), "[]")

    @unittest.skipUnless(sys.platform == "linux" and platform.libc_ver()[0] == "glibc", "the only one that gives each thread its own")
    def test_the_threads_share_one_heap(self):
        code = """if 1:
            import ctypes, sys, threading
            from miga.process import one_heap
            if sys.argv[1:]: one_heap()
            c, all_in = ctypes.CDLL(None), threading.Barrier(8)
            threads = [threading.Thread(target=lambda: (all_in.wait(), c.malloc(100), all_in.wait())) for _ in range(8)]
            [t.start() for t in threads]; [t.join() for t in threads]; c.malloc_stats()"""
        heaps = [subprocess.run([sys.executable, "-c", code, *how], capture_output=True, text=True).stderr.count("Arena ") for how in ([], ["one"])]
        self.assertGreater(heaps[0], 1)
        self.assertEqual(heaps[1], 1)

    def test_the_processes_load_only_what_they_need(self):
        # Where nothing is shared, each one pays for it: the tools of the service, and pypdf when no PDF has come.
        code = "import sys, miga.extract; print([m for m in ('asyncio', 'httpx', 'miga.workers', 'pypdf', 'sqlite3') if m in sys.modules])"
        self.assertEqual(subprocess.check_output([sys.executable, "-c", code], text=True).strip(), "[]")

    def test_at_rest_nothing_with_the_parsers_is_left(self):
        # On its own, because the other tests leave readers open, and the process they are copied from waits for all of them.
        code = """if 1:
            import asyncio, sys
            from miga import workers
            from tests.processes import alive
            workers.SLOW_S = 99
            async def main():
                x = workers.Workers(2, rest=.3)
                await x.warm()
                pids = [t.result().process.pid for t in x.slots]
                if sys.platform != "win32":
                    from multiprocessing import forkserver, resource_tracker
                    pids += forkserver._forkserver._forkserver_pid, resource_tracker._resource_tracker._pid
                print(all(map(alive, pids)))
                await asyncio.sleep(2); print(any(map(alive, pids)))
                print(await x.run(abs, -7, timeout=10)); x.close()
            asyncio.run(main())"""
        self.assertEqual(subprocess.check_output([sys.executable, "-c", code], text=True, timeout=60).split(), ["True", "False", "7"])

    @unittest.skipUnless(w.COPIED, "there is nothing to copy them from")
    def test_where_opening_was_slow_what_they_are_copied_from_stays_longer(self):
        code = """if 1:
            import asyncio
            from multiprocessing import forkserver
            from miga import workers
            from tests.processes import alive
            workers.SLOW_S, workers.KEPT_S = 0, 3
            async def closed(pid):
                for _ in range(200):
                    if not alive(pid): return True
                    await asyncio.sleep(.05)
            async def main():
                x = workers.Workers(1, rest=.3)
                for _ in range(2):
                    pid, parent = await x.run(workers.os.getpid, timeout=30), forkserver._forkserver._forkserver_pid
                    print(parent, await closed(pid), alive(parent))
                print(await closed(parent)); x.close()
            asyncio.run(main())"""
        first, second, last = subprocess.check_output([sys.executable, "-c", code], text=True, timeout=60).splitlines()
        self.assertEqual((first, first.split()[1:], last), (second, ["True", "True"], "True"))
