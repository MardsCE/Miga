"""The processes that parse pages.

Nobody has vetted those pages, so each is parsed in a process that can be stopped, with a limit on its memory. Those processes and
the parsers take most of the memory of the service, and most of the time nobody is reading: after a minute they are closed, and
they open again while the next page downloads. That is why nothing here, nor in the modules it imports, loads a parser.
"""
import asyncio
import contextlib
import ctypes
import functools
import multiprocessing
import resource
import threading
from concurrent.futures import BrokenExecutor, ProcessPoolExecutor
from multiprocessing import forkserver

REST_S = 60
MEMORY = 1536 << 20

try:
    TRIM = ctypes.CDLL("libc.so.6").malloc_trim
except (OSError, AttributeError):       # not glibc
    TRIM = None


def give_back():
    """Returns to the system the memory that is no longer used. Without this, a large page is paid for until the process ends."""
    if TRIM:
        TRIM(0)


def limit_memory():
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))


def extract(*page):
    from .extract import extract
    return extract(*page)


class Workers:
    """One single-process pool per slot. The clock starts when a page gets its process, and a page that hangs, or that
    nobody is waiting for any more, takes down only its own."""

    door = threading.Lock()     # nothing opens while something closes. For all of them, because the process they are copied from is the same

    def __init__(self, n, rest=REST_S):
        self.pools = [None] * n             # for each slot, the task that opens its pool
        self.free, self.turn = set(range(n)), asyncio.Semaphore(n)
        self.coming, self.rest, self.alarm = 0, rest, None
        self.context = multiprocessing.get_context("forkserver")
        self.context.set_forkserver_preload(["miga.extract"])      # new processes start with the parsers loaded

    async def run(self, fn, *args, timeout):
        async with self.turn:
            slot = min(self.free, key=lambda s: self.pools[s] is None)      # one that is already open, if there is any
            self.free.remove(slot)
            try:
                return await self._run(slot, functools.partial(fn, *args), timeout)
            finally:
                self.free.add(slot)
                self._set_alarm()

    async def _run(self, slot, call, timeout):
        pool = await asyncio.shield(self._open(slot))
        healthy = False
        try:
            result = await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(pool, call), timeout)
            healthy = True
            return result
        except (TimeoutError, BrokenExecutor):
            raise
        except Exception:
            healthy = True          # the document is bad, not the process
            raise
        finally:
            if not healthy:
                self.pools[slot] = None
                answers = pool._result_queue        # gone once it is told to stop
                pool.terminate_workers()
                if answers:         # killed halfway through an answer, the thread that reads it would wait for the rest forever
                    answers._writer.close()

    def _open(self, slot):
        task = self.pools[slot]
        if task is None or (task.done() and (task.cancelled() or task.exception())):
            # In a thread, because the first process waits for the parsers to load.
            task = self.pools[slot] = asyncio.create_task(asyncio.to_thread(self._start))
        return task

    def _start(self):
        with self.door:
            # A huge document leaves its process bloated for good; replacing it gives the memory back.
            pool = ProcessPoolExecutor(1, self.context, limit_memory, max_tasks_per_child=40)
            pool.submit(abs, 0)
            return pool

    @contextlib.contextmanager
    def expecting(self):
        """While a page downloads: its process gets ready meanwhile, so that it does not have to wait for it."""
        self.coming += 1
        closed = [s for s in self.free if self.pools[s] is None]
        if closed and self.coming > len(self.free) - len(closed):
            self._open(closed[0])
        try:
            yield
        finally:
            self.coming -= 1
            self._set_alarm()

    def _set_alarm(self):
        if self.alarm:
            self.alarm.cancel()
        self.alarm = asyncio.get_running_loop().call_later(self.rest, self._sleep)

    def _sleep(self):
        if self.coming or len(self.free) < len(self.pools):
            return              # whoever is working sets the alarm again when it finishes
        closing = self._opened()
        self.pools = [None if t and t.done() else t for t in self.pools]
        asyncio.get_running_loop().run_in_executor(None, self._close, closing)

    def _opened(self):
        return [t.result() for t in self.pools if t and t.done() and not t.cancelled() and not t.exception()]

    def _close(self, pools):
        with self.door:
            for p in pools:
                p.shutdown()
            # Python has no public way to stop the process the others are copied from, which weighs as much as they do. It only ends
            # after every copy, so with one left this would wait, and nothing could open meanwhile.
            if not multiprocessing.active_children() and (stop := getattr(forkserver._forkserver, "_stop", None)):
                stop()
        give_back()

    async def warm(self):
        """Opens every process ahead of time; otherwise the first search after a start would miss pages."""
        await asyncio.gather(*(self.run(abs, 0, timeout=60) for _ in self.pools), return_exceptions=True)

    def close(self):
        if self.alarm:
            self.alarm.cancel()
        for p in self._opened():
            p.shutdown(wait=False, cancel_futures=True)
