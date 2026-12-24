#!/usr/bin/env python3
"""What the processes that parse pages cost on this system, with invented pages and no network. From the root of the repo, with its Python:

  python -m evals.processes [HOW_MANY]

It also tells what a page could do on this system if it took over the process that reads it, by trying it from inside.
"""
import ctypes
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PARAGRAPH = "<p>The <b>ferry</b> leaves in winter, says <a href=/council>the council</a>, and the engine was repaired twice that year.</p>"
ROW = "<tr><td>1957</td><td><a href=/x>Harbour</a></td><td>Island</td></tr>"


def page(size):
    part = f"<h2>Winter</h2>{PARAGRAPH * 20}<table><tr><th>Year</th><th>Name</th><th>Place</th></tr>{ROW * 20}</table>"
    return f"<html><head><title>Ferry</title></head><body><article>{part * (size // len(part) + 1)}</article></body></html>".encode()


def memory(pid):
    """MB that are only of this process. On Linux and macOS, what several share is divided among them or not counted."""
    if sys.platform == "win32":
        kernel, sizes = ctypes.WinDLL("kernel32"), (ctypes.c_size_t * 10)()       # PROCESS_MEMORY_COUNTERS_EX: its first two numbers take one place
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel.OpenProcess(0x1010, False, pid))
        kernel.K32GetProcessMemoryInfo(handle, sizes, ctypes.sizeof(sizes))
        kernel.CloseHandle(handle)
        return sizes[9] / 2**20         # PrivateUsage
    if sys.platform == "darwin":
        usage = (ctypes.c_uint64 * 12)()        # rusage_info_v0
        ctypes.CDLL(None).proc_pid_rusage(pid, 0, usage)
        return usage[9] / 2**20         # ri_phys_footprint
    with open(f"/proc/{pid}/smaps_rollup", encoding="utf-8") as f:
        return int(next(line for line in f if line.startswith("Pss_Anon:")).split()[1]) / 1024


def main():
    import asyncio
    import platform

    from miga import workers
    from miga.process import extract
    n = int(sys.argv[1]) if len(sys.argv) > 1 else min(workers.MOST, os.cpu_count() or 1)

    def helpers():
        if not workers.COPIED:
            return []
        from multiprocessing import forkserver, resource_tracker
        return [p for p in (forkserver._forkserver._forkserver_pid, resource_tracker._resource_tracker._pid) if p]

    async def measure():
        x = workers.Workers(n, rest=1)
        pids = lambda: [t.result().process.pid for t in x.slots if t and t.done()] + helpers()     # noqa: E731

        async def read(size):
            began = time.perf_counter()
            await x.run(extract, page(size), "text/html", "https://x.test/", timeout=60)
            return time.perf_counter() - began
        print(f"{platform.platform()}, Python {platform.python_version()}, {os.cpu_count()} processors, {n} processes, {'copied' if workers.COPIED else 'each on its own'}")
        print(f"first page, from rest   {await read(40_000):6.2f} s")
        began = time.perf_counter()
        await x.warm()
        print(f"the other processes     {time.perf_counter() - began:6.2f} s")
        print(f"a page of 40 KB         {min([await read(40_000) for _ in range(5)]):6.3f} s")
        print(f"a page of 1 MB          {await read(1_000_000):6.2f} s")
        await asyncio.gather(*(read(40_000) for _ in range(4 * n)))
        each = [memory(p) for p in pids()]
        print(f"memory, open            {sum(each):6.0f} MB = {' + '.join(f'{m:.0f}' for m in each)}")
        reading = asyncio.gather(*(read(1_000_000) for _ in range(n)))
        top = 0
        while not reading.done():
            top = max(top, sum(memory(p) for p in pids()))
            await asyncio.sleep(.05)
        print(f"memory, {n} pages of 1 MB  {top:4.0f} MB")
        await asyncio.sleep(3)
        print(f"memory, at rest         {sum(memory(p) for p in pids()):6.0f} MB, and the service itself {memory(os.getpid()):.0f}")
        x.close()

    async def try_from_inside():
        from tests.processes import attempt         # not before: those processes load it too
        x = workers.Workers(1)
        with socket.create_server(("127.0.0.1", 0)) as server, tempfile.TemporaryDirectory(dir=Path.home()) as folder:
            mine = Path(folder, "mine")
            mine.write_text("something")
            for what in ("read", mine), ("list", Path.home()), ("write", mine), ("delete", mine), ("connect", server.getsockname()[1]), ("run",), ("reach", os.getpid()):
                answer = await x.run(attempt, *(str(w) if isinstance(w, Path) else w for w in what), timeout=30)
                print(f"from inside, {what[0]:<11}", "IT COULD" if answer.startswith("done") else answer.replace(folder, "...").replace(str(Path.home()), "~"))
        print("what it says of itself ", x.protection())
        x.close()
    asyncio.run(measure())
    asyncio.run(try_from_inside())


if __name__ == "__main__":
    main()
