"""What the tests need to know about processes, on Windows, macOS and Linux. The processes that parse pages load this too, so it has to stay light."""
import contextlib
import ctypes
import errno
import json
import os
import socket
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


def attempt(what, *args):
    """What a page would do with the process that parses it, if it took it over. Returns what was got, or the name of what stopped it."""
    def read(path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def write(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write("changed")

    def connect(port):
        socket.create_connection(("127.0.0.1", port), 5).close()

    def send(port):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(b"x", ("127.0.0.1", port))

    def reach(pid):
        """Into another process: its memory on Windows, and a signal on the others."""
        if sys.platform != "win32":
            return os.kill(pid, 0)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        if not kernel.OpenProcess(0x38, False, pid):        # PROCESS_VM_OPERATION, PROCESS_VM_READ and PROCESS_VM_WRITE
            raise ctypes.WinError(ctypes.get_last_error())
    tries = {"read": read, "list": os.listdir, "write": write, "make a folder": os.mkdir, "delete": os.remove, "rename": lambda path: os.rename(path, path + "2"),
             "change its permissions": lambda path: os.chmod(path, 0o777), "connect": connect, "send": send, "run": lambda: subprocess.run([sys.executable, "-c", ""]).returncode,
             "become": lambda: os.execv(sys.executable, [sys.executable, "-c", ""]), "fork": lambda: os.fork() or os._exit(0), "reach": reach}
    try:
        return f"done: {tries[what](*args)}"
    except Exception as e:
        return f"{type(e).__name__}: {e}"


def serve(pipe, jailed=True):
    from miga import process
    process.serve(pipe, jailed)


def liar(pipe, jailed=True):
    """A process that a page took over. What it answers would run a program in whoever loads it with pickle."""
    from miga import jail

    class Bomb:
        def __reduce__(self):
            return os.abort, ()
    pipe.send_bytes(json.dumps([None, [sorted(jail.PROMISED), ""]]).encode())
    with contextlib.suppress(EOFError, OSError):
        while True:
            pipe.recv()
            pipe.send(Bomb())


def ends_if_jailed(pipe, jailed=True):
    if jailed:
        os._exit(1)
    serve(pipe, jailed)


def installed_somewhere_odd(pipe, jailed=True):
    """The folder with the packages is not where it was looked for."""
    from miga import jail
    found = jail.folders()
    jail.folders = lambda: found[:1]
    serve(pipe, jailed)


def without_landlock(pipe, jailed=True):
    from miga import jail

    def _landlock():
        raise OSError(errno.ENOSYS, "Function not implemented")
    jail._landlock = _landlock
    serve(pipe, jailed)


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
