"""What the tests need to know about processes, on Windows, macOS and Linux. The processes that parse pages load this too, so it has to stay light."""
import ctypes
import os
import subprocess
import sys
import time


def hang(*_):
    time.sleep(60)


def hang_hard(*_):
    """One endless instruction: Python never gets the chance to do anything else in this process, not even to notice a signal of its own."""
    sum(iter(int, 1))


def nap(seconds):
    time.sleep(seconds)
    return "done"


def slow(*page):
    time.sleep(.7)
    from miga.process import extract
    return extract(*page)


def hoard(megabytes):
    """Asks for memory little by little, as a parser would, and says how much it got."""
    kept = []
    try:
        for _ in range(megabytes // 4):
            kept.append(b"x" * (4 << 20))
    except MemoryError:
        pass
    return 4 * len(kept)


def crash():
    os.abort()


def alive(pid):
    if sys.platform == "win32":     # there, os.kill(pid, 0) sends a Ctrl+C
        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel.OpenProcess(0x100000, False, pid))      # SYNCHRONIZE
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 0x102       # WAIT_TIMEOUT
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        if sys.platform == "linux":         # the image has no ps
            with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
                state = f.read().rpartition(")")[2].split()[0]
        else:
            state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
    except OSError:
        return False
    return state[:1] not in ("Z", "")       # a zombie has ended, but nobody has asked how; in a container it may stay like that
