"""The processes that parse pages: closed while nobody reads, and ready when a page arrives."""
import asyncio
import os
import subprocess
import sys
import time
import unittest

from tests.test_reader import PAGE, reader, reply

from miga import workers as w


def nap(seconds):
    time.sleep(seconds)
    return "done"


def alive(pid):
    try:
        os.kill(pid, 0)
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rpartition(")")[2].split()[0] != "Z"
    except OSError:
        return False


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
            await self.until(lambda: x.pools == [None])
            await asyncio.sleep(.1)
        self.assertEqual(await busy.run(abs, -1, timeout=10), 1)

    async def test_only_as_many_as_needed_are_opened(self):
        x = self.make(4, rest=60)
        opened = lambda: sum(p is not None for p in x.pools)    # noqa: E731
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

    async def test_the_reader_opens_them_while_the_page_downloads(self):
        seen = []

        def answer(q):
            seen.append(sum(p is not None for p in rd.workers.pools))
            return reply(PAGE)
        rd = reader(answer)
        self.addAsyncCleanup(rd.close)
        self.assertIn("Rosenblatt", (await rd.read("https://x.test/"))["content"])
        self.assertEqual(seen, [1])


class Weight(unittest.TestCase):
    def test_the_server_does_not_load_the_parsers(self):
        code = "import sys, miga.server; print([m for m in ('lxml', 'trafilatura', 'pypdf') if m in sys.modules])"
        self.assertEqual(subprocess.check_output([sys.executable, "-c", code], text=True).strip(), "[]")

    def test_at_rest_nothing_with_the_parsers_is_left(self):
        # On its own, because the other tests leave readers open, and the process they are copied from waits for all of them.
        code = """if 1:
            import asyncio
            from pathlib import Path
            from miga.workers import Workers
            def children():      # from /proc: the image has neither ps nor pgrep
                ours = Path("/proc/self/task").glob("*/children")
                return sum(b"forkserver" in Path(f"/proc/{pid}/cmdline").read_bytes() for f in ours for pid in f.read_text().split())
            async def main():
                x = Workers(2, rest=.3)
                await x.warm(); print(children())
                await asyncio.sleep(2); print(children())
                print(await x.run(abs, -7, timeout=10)); x.close()
            asyncio.run(main())"""
        self.assertEqual(subprocess.check_output([sys.executable, "-c", code], text=True, timeout=60).split(), ["1", "0", "7"])
