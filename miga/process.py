"""What a process that parses pages does, and what keeps it within bounds on each system:

|                                    | Linux                                     | macOS                                  | Windows         |
|---|---|---|---|
| it cannot take all the memory      | RLIMIT_AS                                 | the same, but only since macOS 12      | a job object    |
| a page that hangs is cut           | the service kills the process             | the same                               | the same        |
| the service was killed: it ends    | its pipe closes; while it parses, SIGALRM | the same                               | a job object    |

On Windows the processes share nothing, so each one pays for what this module imports: nothing heavy belongs here.
"""
import contextlib
import ctypes
import functools
import json
import signal
import struct
import sys

# The hardest pages that can be read in time needed 460 MB. With four processes, it adds up to the 3 GB that the container allows.
MEMORY = 768 << 20
OPEN_S = 60             # loading the parsers takes half a second, and much more on a slow disk with an antivirus
LATE_S = 5              # how long after its time was up a page that hangs is cut if there is no service left to do it

JOB_LIMITS = 9          # JobObjectExtendedLimitInformation
PROCESSES, PROCESS_MEMORY, NO_CRASH_DIALOG, KILL_ON_CLOSE = 0x8, 0x100, 0x400, 0x2000


class NotParsed(Exception):
    """The page could not be parsed; the message says why."""


def extract(*page):
    from .extract import extract
    return extract(*page)


def job_limits(flags, memory=0, processes=0):
    """A JOBOBJECT_EXTENDED_LIMIT_INFORMATION with only these three fields."""
    return struct.pack("16xI20xI68xQ24x", flags, processes, memory)


def join_job(flags, memory=0, processes=0):
    """Windows: puts this process, and those it starts from now on, in a new group with these limits, for as long as it lives."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = kernel.GetCurrentProcess.restype = ctypes.c_void_p
    job, me, limits = ctypes.c_void_p(kernel.CreateJobObjectW(None, None)), ctypes.c_void_p(kernel.GetCurrentProcess()), job_limits(flags, memory, processes)
    if not (job and kernel.SetInformationJobObject(job, JOB_LIMITS, limits, len(limits)) and kernel.AssignProcessToJobObject(job, me)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not flags & KILL_ON_CLOSE:       # the limits stay, and without the handle this process cannot change them
        kernel.CloseHandle(job)


@functools.cache
def take_along():
    """Windows: every process that this one starts from now on ends with it, even when it is killed. On the other systems, see `serve`."""
    if sys.platform == "win32":
        join_job(KILL_ON_CLOSE)         # its handle stays open on purpose: the system closes it when this process ends, however it ends


def limit_memory():
    if sys.platform == "win32":
        return join_job(PROCESS_MEMORY | NO_CRASH_DIALOG, MEMORY)
    import resource
    limit = MEMORY + (reserved(resource) if sys.platform == "darwin" else 0)
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def reserved(resource):
    """macOS counts all the addresses a process has reserved, some 400 GB on Apple silicon before it does anything, and refuses a limit below that.
    So the limits it refuses tell how much it is, to the next 16 MB. What was reserved and not used yet stays free to use: on Apple silicon, a process
    with 768 MB more got to 1,020. Before macOS 12 it accepts any limit, and then does not apply it."""
    size, step = 0, 1 << 47
    hard = resource.getrlimit(resource.RLIMIT_AS)[1]
    while step >= 16 << 20:
        try:
            resource.setrlimit(resource.RLIMIT_AS, (size + step, hard))
        except ValueError:
            size += step
        step >>= 1
    return size + 2 * step


def _returner():
    try:
        if sys.platform == "win32":
            return ctypes.CDLL("ucrtbase")._heapmin
        if sys.platform == "darwin":
            relieve = ctypes.CDLL(None).malloc_zone_pressure_relief
            relieve.argtypes, relieve.restype = (ctypes.c_void_p, ctypes.c_size_t), ctypes.c_size_t
            return lambda: relieve(None, 0)
        trim = ctypes.CDLL("libc.so.6").malloc_trim
        return lambda: trim(0)
    except (OSError, AttributeError):       # another C library
        return lambda: None


_return = _returner()


def one_heap():
    """Linux: its C library gives every thread a heap of its own, up to 8 for each processor. A page leaves holes in the heap of whichever thread it
    went through, and those are never given back: after 45 searches they were 17 MB. It has to go before there are threads."""
    if sys.platform == "linux":
        with contextlib.suppress(OSError, AttributeError):      # another C library
            ctypes.CDLL("libc.so.6").mallopt(-8, 1)         # M_ARENA_MAX


def give_back():
    """Returns to the system the memory that is no longer used. Without this, a large page is paid for until the process ends."""
    _return()


def serve(pipe, jailed=True):
    """Parses the pages that come through the pipe, one after another, until the other end closes.

    It answers in JSON: what `pipe.send` writes can run code when it is received, and a page that took over this process would be in the service too."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)        # Ctrl+C reaches everything in the terminal, and it is for the service to decide
    limit_memory()
    from . import extract, jail     # noqa: F401
    with contextlib.suppress(EOFError, OSError):        # the service is gone
        pipe.send_bytes(_answer(OPEN_S, jail.shut if jailed else list, ()))
        while True:
            pipe.send_bytes(_answer(*pipe.recv()))      # with no name for the page, which would be kept until the next one


def _answer(timeout, fn, args):
    """[None, what fn returns] or [the kind of failure, what it says]"""
    _cut_after(timeout + LATE_S)
    try:
        answer = None, fn(*args)
    except ValueError as e:
        answer = "ValueError", str(e)
    except Exception as e:
        answer = "NotParsed", type(e).__name__
    finally:
        _cut_after(0)
    return json.dumps(answer).encode()


def _cut_after(seconds):
    """Nothing in Python runs while a parser hangs, so it is the system that ends this process then, in case the service no longer can."""
    if hasattr(signal, "setitimer"):        # on Windows there is no need: see `take_along`
        signal.setitimer(signal.ITIMER_REAL, seconds)
