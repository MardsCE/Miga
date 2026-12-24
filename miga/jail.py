"""Takes away from a process whatever it does not need to parse pages. Nobody has vetted those pages, and most of what parses them is written in C. If
one of them took over its process, it could not...

|                              | Linux                              | macOS       | Windows                             |
|---|---|---|---|
| read the files of the user   | Landlock                           | its sandbox | **it could**                        |
| write, delete or change them | a filter of system calls, Landlock | its sandbox | integrity level                     |
| use the network              | the filter                         | its sandbox | **it could**                        |
| start programs               | the filter, Landlock               | its sandbox | a job object                        |
| reach into other programs    | the filter, Landlock               | its sandbox | integrity level, no graphical calls |

None of it needs an administrator, and a process cannot undo it. Each part is used where the system has it: a page read with less protection is better
than no page. What is refused looks to the parsers like a file that cannot be opened, so nothing ends abruptly because of this.
"""
import ctypes
import errno
import importlib.util
import os
import struct
import sys

from . import process

READ, WRITE, NETWORK, PROGRAMS, SCREEN = "read files", "write files", "use the network", "start programs", "look at the screen"
# What each system should stop. With less than this, Miga says so.
PROMISED = {WRITE, PROGRAMS} if sys.platform == "win32" else {READ, WRITE, NETWORK, PROGRAMS}


def shut():
    """From here on, this process can compute, load Python modules, and use what it has open. Returns what it can no longer do, and what went wrong."""
    cannot, wrong = set(), []
    for part in _let_go, *{"linux": (_privileges, _landlock, _filter), "darwin": (_sandbox,), "win32": (_alone, _no_screen, _lower)}.get(sys.platform, ()):
        try:
            cannot |= part()
        except Exception as e:      # this system does not have it
            wrong.append(f"{part.__name__.strip('_')}: {e!r}")
    if READ in cannot:
        _still_reads()
    return sorted(cannot), "; ".join(wrong)


def _let_go():
    """What it was born with: the terminal, where it could read what is typed or type itself, and ways to disturb the processes that started it."""
    nothing = os.open(os.devnull, os.O_RDWR)
    for fd in range(3):
        os.dup2(nothing, fd)
    if nothing > 2:
        os.close(nothing)
    if sys.platform == "win32":
        import multiprocessing
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.FreeConsole()
        # Python leaves here a handle of the service that can copy any other, and so take it over: learn.microsoft.com, "Process Security and Access Rights"
        if not kernel.CloseHandle(ctypes.c_void_p(multiprocessing.parent_process().sentinel)):
            raise ctypes.WinError(ctypes.get_last_error())
        return set()
    from multiprocessing import forkserver, resource_tracker
    for helper, name in (forkserver._forkserver, "_forkserver_alive_fd"), (resource_tracker._resource_tracker, "_fd"):
        if (fd := getattr(helper, name, None)) is not None:
            os.close(fd)
            setattr(helper, name, None)
    return set()


def folders():
    """Where Python looks for modules. Most are loaded by now, but not those of each alphabet, nor all of what reads PDFs. There is nothing of the user in them."""
    import trafilatura
    lib = os.path.dirname(os.path.dirname(os.__file__))         # with its libraries in C next to its modules
    system = ("/System", "/usr/lib", "/usr/share") if sys.platform == "darwin" else ("/usr/lib", "/usr/lib64", "/lib", "/lib64")
    found = (lib, os.path.dirname(os.path.dirname(trafilatura.__file__)), os.path.dirname(__file__), *system)
    return list(dict.fromkeys(_real(f) for f in found if os.path.isdir(f)))


def _real(folder):
    """Without links. And a Mac takes several spellings of a name, with other capitals or accents, but its sandbox compares with the one on the disk."""
    if sys.platform != "darwin":
        return os.path.realpath(folder)
    import fcntl
    fd = os.open(folder, os.O_RDONLY)
    try:
        return os.fsdecode(fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024)).rstrip(b"\0"))
    finally:
        os.close(fd)


def _still_reads():
    """Python may be installed in some way that nobody thought of. Then only the pages that need one module more would be lost, and nobody would
    know why. So it is better not to start."""
    try:
        for name in "encodings.cp037", "trafilatura", "lxml", "pypdf", "miga.process":
            with open(importlib.util.find_spec(name).origin, "rb") as f:
                f.read(1)
        importlib.import_module("_codecs_jp")       # a library in C needs one permission more
    except (AttributeError, ImportError, OSError) as e:
        raise ValueError(f"Python could no longer load what it needs: {e!r}") from None


# ── Linux ──

NO_NEW_PRIVS, CAPABILITIES_3 = 38, 0x20080522       # linux/prctl.h, linux/capability.h
READ_FILE, READ_DIR = 4, 8                          # linux/landlock.h

# The only system calls it can make, by their number on x86-64 and on ARM64, which does without the oldest ones. Reading a page takes a dozen of
# them; the rest are for other C libraries, versions of Python and kernels. None can start or reach another program, open a connection or change a file.
ALLOWED = {
    # memory
    "madvise": (28, 233), "brk": (12, 214), "mmap": (9, 222), "munmap": (11, 215), "mremap": (25, 216), "mprotect": (10, 226), "mincore": (27, 232),
    "membarrier": (324, 283),
    # files that are open already, or that Landlock lets it open; and the answer
    "read": (0, 63), "close": (3, 57), "lseek": (8, 62), "fstat": (5, 80), "stat": (4, None), "lstat": (6, None), "newfstatat": (262, 79), "statx": (332, 291),
    "pread64": (17, 67), "readv": (19, 65), "access": (21, None), "faccessat": (269, 48), "readlink": (89, None), "readlinkat": (267, 78),
    "getdents64": (217, 61), "getcwd": (79, 17), "write": (1, 64), "writev": (20, 66),
    # waiting, and the time
    "futex": (202, 98), "sched_yield": (24, 124), "poll": (7, None), "ppoll": (271, 73), "select": (23, None), "pselect6": (270, 72), "nanosleep": (35, 101),
    "clock_nanosleep": (230, 115), "clock_gettime": (228, 113), "clock_getres": (229, 114), "gettimeofday": (96, 169), "time": (201, None), "times": (100, 153),
    "getitimer": (36, 102), "setitimer": (38, 103), "restart_syscall": (219, 128),
    # itself
    "rt_sigaction": (13, 134), "rt_sigprocmask": (14, 135), "rt_sigreturn": (15, 139), "sigaltstack": (131, 132), "exit": (60, 93), "exit_group": (231, 94),
    "getpid": (39, 172), "getppid": (110, 173), "gettid": (186, 178), "getuid": (102, 174), "geteuid": (107, 175), "getgid": (104, 176), "getegid": (108, 177),
    "getrlimit": (97, 163), "getrusage": (98, 165), "sched_getaffinity": (204, 123), "uname": (63, 160), "sysinfo": (99, 179), "getrandom": (318, 278),
    "rseq": (334, 293)}
# From this one on, the numbers are the same everywhere, and they are answered as in Linux 5.0, which did not have them. The C libraries know how to do without.
FIRST_NEW = 424
WRITING = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC
ARCHITECTURES = {("x86_64", 8): (0, 0xC000003E, 317), ("aarch64", 8): (1, 0xC00000B7, 277)}    # column above, name for the filter, number of seccomp()


def _system(number, *args):
    """A system call by its number, because the C libraries have no names for these."""
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    if (answer := libc.syscall(*(ctypes.c_long(a) if isinstance(a, int) else a for a in (number, *args)))) < 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    return answer


def _privileges():
    libc = ctypes.CDLL(None)
    libc.prctl(NO_NEW_PRIVS, *map(ctypes.c_ulong, (1, 0, 0, 0)))        # the next two parts need it
    libc.capset(struct.pack("Ii", CAPABILITIES_3, 0), bytes(24))        # none, in case it is root who runs Miga
    return set()


def _landlock():
    """Only those folders can be read, and nothing written: docs.kernel.org/userspace-api/landlock.html. As that page says, each version adds things to ask for.
    It is in Linux since 5.13, but some systems leave it out, such as Raspberry Pi OS."""
    version = _system(444, None, 0, 1)
    files = (1 << 13 + sum(version >= v for v in (2, 3, 5, 9))) - 1
    network = 15 if version >= 10 else 3 if version >= 4 else 0
    others = 3 if version >= 6 else 0           # their signals and their abstract sockets
    rules = _system(444, struct.pack("QQQ", files, network, others), 24, 0)
    for folder in folders():
        fd = os.open(folder, os.O_PATH)
        _system(445, rules, 1, struct.pack("=Qi", READ_FILE | READ_DIR, fd), 0)
        os.close(fd)
    _system(446, rules, 0)
    os.close(rules)
    return {READ, PROGRAMS} | ({WRITE} if version >= 3 else set())      # before, it could still empty a file


def _filter():
    machine = os.uname().machine, ctypes.sizeof(ctypes.c_void_p)
    if machine not in ARCHITECTURES:
        raise OSError(f"not written for {machine}")
    column, name, seccomp = ARCHITECTURES[machine]
    program = filter_program(column, name, os.getpid())
    code = ctypes.create_string_buffer(program, len(program))
    # Mode 1 is a filter. Without the 4, kernels before 5.16 also turn off a part of the processor in exchange, and everything is slower.
    _system(seccomp, 1, 4, struct.pack("HP", len(program) // 8, ctypes.addressof(code)))
    return {WRITE, NETWORK, PROGRAMS}


def filter_program(column, architecture, pid):
    """What the kernel runs before each system call: docs.kernel.org/userspace-api/seccomp_filter.html"""
    load, equal, at_least, any_bit, answer = 0x20, 0x15, 0x35, 0x45, 0x06
    allow, refuse, unknown = 0x7FFF0000, 0x50000 | errno.EPERM, 0x50000 | errno.ENOSYS

    def step(what, value, yes=0, no=0):     # how many steps to skip if it is true, and if it is not
        return struct.pack("HBBI", what, yes, no, value)

    def unless(numbers, argument, *test):
        """This call is refused if one of its arguments passes the test."""
        if numbers[column] is None:
            return []
        return [step(equal, numbers[column], 0, 4), step(load, 16 + 8 * argument), step(*test), step(answer, refuse), step(answer, allow)]
    return b"".join([
        step(load, 4), step(equal, architecture, 1), step(answer, refuse),          # on x86-64, the numbers of 32 bits mean something else
        step(load, 0), step(at_least, FIRST_NEW, 0, 1), step(answer, unknown),
        *(s for numbers in ALLOWED.values() if numbers[column] is not None for s in (step(equal, numbers[column], 0, 1), step(answer, allow))),
        *unless((2, None), 1, any_bit, WRITING, 0, 1), *unless((257, 56), 2, any_bit, WRITING, 0, 1),      # open, openat
        *unless((72, 25), 1, any_bit, 8, 0, 1),         # fcntl: with those that have this bit, the system would send signals to any process for it
        *unless((234, 131), 0, equal, pid, 1, 0),       # tgkill: only itself, which is how a process ends when something is very wrong
        *unless((302, 261), 0, equal, 0, 1, 0),         # prlimit64: only its own limits
        step(answer, refuse)])


# ── macOS ──

# What browsers use. The second line is what the first one leaves out, according to Firefox. Names and sizes of files can still be asked for.
PROFILE = """(version 1)
(deny default)
(deny process-info* nvram* iokit-get-properties file-map-executable)
(allow process-info-pidinfo (target self))
(allow signal (target self))
(allow sysctl-read)
(allow file-read-metadata)
(allow file-read* file-map-executable {})"""


def _sandbox():
    lib, readable, error = ctypes.CDLL(None), folders(), ctypes.c_char_p()
    lib.sandbox_init_with_parameters.argtypes = ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_char_p)
    profile = PROFILE.format(" ".join(f'(subpath (param "{i}"))' for i in range(len(readable))))
    named = [x for i, folder in enumerate(readable) for x in (str(i).encode(), os.fsencode(folder))]
    if lib.sandbox_init_with_parameters(profile.encode(), 0, (ctypes.c_char_p * (len(named) + 1))(*named), ctypes.byref(error)):
        raise OSError((error.value or b"no reason given").decode(errors="replace"))
    return {READ, WRITE, NETWORK, PROGRAMS}


# ── Windows ──

ADJUST_PRIVILEGES, ADJUST_DEFAULT, INTEGRITY_LEVEL, INTEGRITY = 0x20, 0x80, 25, 0x20        # winnt.h
GRAPHICAL_CALLS = 4         # ProcessSystemCallDisablePolicy
REMOVED = 4                 # SE_PRIVILEGE_REMOVED
UNTRUSTED = struct.pack("<BB6sI", 1, 1, b"\0\0\0\0\0\x10", 0)       # S-1-16-0, the lowest level, the one of the pages in Chrome


def _alone():
    process.join_job(process.PROCESSES, processes=1)
    return {PROGRAMS}


def _no_screen():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    ctypes.WinDLL("user32")         # what reads encrypted PDFs needs it, and it cannot be loaded after this
    if not kernel.SetProcessMitigationPolicy(GRAPHICAL_CALLS, struct.pack("I", 1), ctypes.c_size_t(4)):
        raise ctypes.WinError(ctypes.get_last_error())
    return {SCREEN}


def _lower():
    """Below the level of every file and program of the user, which it can then read, but not change."""
    kernel, security = (ctypes.WinDLL(name, use_last_error=True) for name in ("kernel32", "advapi32"))
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    token = ctypes.c_void_p()
    if not security.OpenProcessToken(ctypes.c_void_p(kernel.GetCurrentProcess()), ADJUST_PRIVILEGES | ADJUST_DEFAULT, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    # Every privilege, such as turning off the computer, but 23: without that one it could not reach its own modules in some folders.
    privileges = [n for n in range(2, 37) if n != 23]
    security.AdjustTokenPrivileges(token, False, struct.pack(f"I{3 * len(privileges)}I", len(privileges), *(x for n in privileges for x in (n, 0, REMOVED))), 0, None, None)
    label = ctypes.create_string_buffer(mandatory_label(0), 28)
    label.raw = mandatory_label(ctypes.addressof(label))
    done, error = security.SetTokenInformation(token, INTEGRITY_LEVEL, label, len(label)), ctypes.get_last_error()
    kernel.CloseHandle(token)
    if not done:
        raise ctypes.WinError(error)
    return {WRITE}


def mandatory_label(address):
    """A TOKEN_MANDATORY_LABEL that will be at this address, with its level right after it, which is where it points to."""
    return struct.pack("PI4x", address + 16, INTEGRITY) + UNTRUSTED
