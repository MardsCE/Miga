"""The processes that parse pages, seen from the service. What each one does, and its limits, are in process.py.

Nobody has vetted those pages, so each is parsed in a process that can be stopped, with a limit on its memory. Those processes and
the parsers take most of the memory of the service, and most of the time nobody is reading: after a minute they are closed, and
they open again while the next page downloads. That is why nothing here, nor in the modules it imports, loads a parser.
"""
import asyncio
import contextlib
import json
import multiprocessing
import os
import signal
import sys
import threading
import time
from multiprocessing import util
from multiprocessing.connection import wait

from .jail import PROMISED
from .process import OPEN_S, NotParsed, give_back, serve, take_along

REST_S = 60
# With a busy disk and little memory to spare, the system lets go of the files of the parsers in that minute, and reading them again took from 6 to 30 s: the search had
# to do without its pages. So where opening took over SLOW_S once, the process that the others are copied from, some 45 MB, stays this long. From it, a copy takes no disk.
KEPT_S, SLOW_S = 900, 1.5
LONGEST_ANSWER = 16 << 20       # the longest text takes 6 MB
PAGES = 40          # a huge document leaves its process bloated for good; replacing it after this many pages gives the memory back

# Copied from a process that has already loaded the parsers, a new one is ready at once and shares most of its memory with the others. Windows
# cannot do that: there each one loads its own.
COPIED = "forkserver" in multiprocessing.get_all_start_methods()
MOST = 4 if COPIED else 3       # where each one weighs 28 MB, the fourth is not worth it: with three searches at once, 4.3 pages of each arrived instead of 4.1


def _find_again():
    """The process that the others are copied from listens in a folder that the system may delete, after a few days without use. Python does not look, and
    then no other could be opened. So that one is closed, and the next copy opens another. The copies that are reading can finish."""
    from multiprocessing import forkserver
    os.makedirs(util.get_temp_dir(), 0o700, exist_ok=True)
    helper = forkserver._forkserver
    address, pid = getattr(helper, "_forkserver_address", None), getattr(helper, "_forkserver_pid", None)
    if pid and address and not util.is_abstract_socket_namespace(address) and not os.path.exists(address):
        with contextlib.suppress(OSError):      # it may have ended, and what `_stop` deletes at the end is not there
            os.kill(pid, signal.SIGKILL)        # otherwise `_stop` could wait for every copy
            helper._stop()


class Process:
    """One of them. Its methods block, except `kill`. Nothing it sends is trusted: a page could have taken it over."""

    def __init__(self, jailed=True):
        context = multiprocessing.get_context("forkserver" if COPIED else "spawn")
        if COPIED:
            context.set_forkserver_preload(["miga.extract", "miga.jail", "pypdf", "pypdf.filters"])
            _find_again()
        self.pipe, theirs = context.Pipe()
        self.process = context.Process(target=serve, args=(theirs, jailed), daemon=True)
        self.process.start()
        theirs.close()              # so that the pipe breaks when the process ends
        self.left = PAGES
        self.alive, self.kill = self.process.is_alive, self.process.kill

    def ready(self):
        # Not only the pipe: on Windows, one that ends before it takes its end of it does not break it.
        if self.pipe not in wait([self.pipe, self.process.sentinel], OPEN_S):
            self.kill()
            raise NotParsed("its process did not start")
        failure, answer = self._receive()
        if failure:
            self.kill()
            raise NotParsed(answer)
        self.cannot, self.why = answer or ([], "")

    def ask(self, timeout, fn, args):
        with contextlib.suppress(OSError):
            self.pipe.send((timeout, fn, args))
        return self._receive()

    def _receive(self):
        try:
            failure, answer = json.loads(self.pipe.recv_bytes(LONGEST_ANSWER))
            return failure, answer
        except (EOFError, OSError):
            raise NotParsed("its process ended") from None
        except (ValueError, TypeError, RecursionError):
            raise NotParsed("its process did not answer as it should") from None

    def end(self):
        self.kill()
        self.process.join()


class Workers:
    """One process per slot. The clock starts when a page gets its process, and a page that hangs, or that nobody is waiting for
    any more, takes down only its own."""

    door = threading.Lock()     # nothing opens while something closes. For all of them, because the process they are copied from is the same

    def __init__(self, n, rest=REST_S):
        self.slots = [None] * n             # for each one, the task that opens its process
        self.free, self.turn = set(range(n)), asyncio.Semaphore(n)
        self.coming, self.rest, self.alarm, self.closed = 0, rest, None, False
        self.odd, self.last, self.told, self.slow = 0, None, None, False
        take_along()

    async def run(self, fn, *args, timeout):
        async with self.turn:
            slot = min(self.free, key=lambda s: self.slots[s] is None)      # one that is already open, if there is any
            self.free.remove(slot)
            try:
                return await self._run(slot, fn, args, timeout)
            finally:
                self.free.add(slot)
                self._set_alarm()

    async def _run(self, slot, fn, args, timeout):
        process = await asyncio.shield(self._open(slot))
        healthy = False
        try:
            failure, answer = await asyncio.wait_for(asyncio.to_thread(process.ask, timeout, fn, args), timeout)
            process.left -= 1
            healthy = process.left > 0
        finally:
            if not healthy:         # it also wakes up the thread that waits for its answer
                process.kill()
                self.slots[slot] = None
        if not healthy:
            self._open(slot)
        if failure:
            raise (ValueError if failure == "ValueError" else NotParsed)(answer)
        return answer

    def _open(self, slot):
        task = self.slots[slot]
        if task is None or (task.done() and (task.cancelled() or task.exception() or not task.result().alive())):
            task = self.slots[slot] = asyncio.create_task(asyncio.to_thread(self._start))      # in a thread, because the parsers take a while to load
        return task

    def _start(self):
        # On a system where nobody has tried it, closing itself in could leave a process unable to answer. Reading pages goes first: after two in a row
        # that do not open like that but do without it, the rest go without it.
        process = None
        if self.odd < 2:
            try:
                process = self._ready(jailed=True)
                self.odd = 0
            except NotParsed as e:
                if self.closed:
                    raise
                self.why = f"one that gave up its permissions did not open: {e}"
        if not process:
            process = self._ready(jailed=False)
            process.why = self.why
            self.odd += 1       # not before: if this one does not open either, it was something else
        self.last = process
        if (could := PROMISED - set(process.cannot)) and process.why != self.told:
            print(f"Pages are read as always, but what parses them could {', '.join(sorted(could))} here: {process.why}", file=sys.stderr, flush=True)
            self.told = process.why
        return process

    def protection(self):
        """What the least protected of the open processes cannot do and what it could, or the last one if all are closed. For /health."""
        if not self.last:
            return None
        p = min(self._opened() or [self.last], key=lambda p: len(p.cannot))
        return {"cannot": p.cannot, "could": sorted(PROMISED - set(p.cannot)), "why": p.why}

    def _ready(self, jailed):
        with self.door:
            began = time.monotonic()
            process = Process(jailed)
            self.slow |= COPIED and time.monotonic() - began > SLOW_S
        process.ready()
        if self.closed:         # meanwhile, so `close` did not see it
            process.end()
        return process

    @contextlib.contextmanager
    def expecting(self):
        """While a page downloads: its process gets ready meanwhile, so that it does not have to wait for it."""
        self.coming += 1
        closed = [s for s in self.free if self.slots[s] is None]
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

    def _sleep(self, last=False):
        if self.coming or len(self.free) < len(self.slots):
            return              # whoever is working sets the alarm again when it finishes
        closing, loop = self._opened(), asyncio.get_running_loop()
        self.slots = [None if t and t.done() else t for t in self.slots]
        if keep := self.slow and not last:
            self.alarm = loop.call_later(KEPT_S, self._sleep, True)
        loop.run_in_executor(None, self._close, closing, keep)

    def _opened(self):
        return [t.result() for t in self.slots if t and t.done() and not t.cancelled() and not t.exception()]

    def _close(self, processes, keep=False):
        with self.door:
            for p in processes:
                p.end()
            # Python has no public way to stop the process the others are copied from, which weighs as much as they do. It only ends
            # after every copy, so with one left this would wait, and nothing could open meanwhile.
            if COPIED and not keep and not multiprocessing.active_children():
                from multiprocessing import forkserver, resource_tracker
                for helper in forkserver._forkserver, resource_tracker._resource_tracker:       # the second one, which looks after things not used here, comes with the first
                    with contextlib.suppress(FileNotFoundError):    # its socket, if the system deleted that folder; by then it has ended
                        getattr(helper, "_stop", lambda: None)()
        give_back()

    async def warm(self):
        """Opens every process ahead of time; otherwise the first search after a start would miss pages."""
        await asyncio.gather(*(self.run(abs, 0, timeout=60) for _ in self.slots), return_exceptions=True)

    def close(self):
        self.closed = True
        if self.alarm:
            self.alarm.cancel()
        for p in self._opened():
            p.kill()
