"""Takes away from a process whatever it does not need to parse pages. Nobody has vetted those pages, and most of what parses them is written in C. If
one of them took over its process, it could not...

|                              | Linux                                  | macOS       | Windows                               |
|---|---|---|---|
| read the files of the user   | Landlock, since Linux 5.13             | its sandbox | **it could**                          |
| write, delete or change any  | the same, and a filter of system calls | its sandbox | integrity level                       |
| use the network              | the filter                             | its sandbox | **it could**                          |
| start programs               | the filter, Landlock                   | its sandbox | a job object, in process.py           |
| reach into other programs    | the filter, Landlock                   | its sandbox | integrity level; no screen, clipboard |

None of it needs an administrator, and a process cannot undo it. Each part is used where the system has it: a page read with less protection is better
than no page. What is refused looks to the parsers like a file that cannot be opened, so nothing ends abruptly because of this.
"""
import contextlib
import ctypes
import errno
import os
import struct
import sys

READ, WRITE, NETWORK, PROGRAMS = "read files", "write files", "use the network", "start programs"


def shut():
    """From here on, this process can compute, load Python modules, and use what it has open. Returns what it can no longer do."""
    with contextlib.suppress(OSError):
        let_go()
    cannot = set()
    for part in {"linux": (_privileges, _landlock, _filter, _limits), "darwin": (_sandbox, _limits), "win32": (_lower,)}.get(sys.platform, ()):
        with contextlib.suppress(OSError, AttributeError, LookupError, ValueError):     # this system does not have it
            cannot |= part()
    return sorted(cannot)


def let_go():
    """What it was born with: the terminal, where it could read what is typed or type itself, and ways to disturb the processes that started it."""
    nothing = os.open(os.devnull, os.O_RDWR)
    for fd in range(3):
        os.dup2(nothing, fd)
    os.close(nothing)
    if sys.platform == "win32":
        import multiprocessing
        kernel = ctypes.WinDLL("kernel32")
        kernel.FreeConsole()
        # Python leaves here a handle of the service that can copy any other, and so take it over: learn.microsoft.com, "Process Security and Access Rights"
        kernel.CloseHandle(ctypes.c_void_p(multiprocessing.parent_process().sentinel))
        return
    from multiprocessing import forkserver, resource_tracker
    for helper, name in (forkserver._forkserver, "_forkserver_alive_fd"), (resource_tracker._resource_tracker, "_fd"):
        if (fd := getattr(helper, name, None)) is not None:
            os.close(fd)
            setattr(helper, name, None)


def folders():
    """Where Python looks for modules. Most are loaded by now, but not those of each alphabet, nor what reads PDFs. There is nothing of the user in them."""
    import trafilatura
    lib = os.path.dirname(os.path.dirname(os.__file__))         # with its libraries in C next to its modules
    system = ("/usr/lib", "/System") if sys.platform == "darwin" else ("/usr/lib", "/usr/lib64", "/lib", "/lib64")
    ours = (os.path.dirname(os.path.dirname(f)) for f in (trafilatura.__file__, __file__))
    return [f for f in dict.fromkeys(map(os.path.realpath, (lib, *ours, *system))) if os.path.isdir(f)]


def _limits():
    import resource
    for limit in (resource.RLIMIT_NPROC, resource.RLIMIT_FSIZE):        # no more processes, and no file can grow: for where there is nothing better
        resource.setrlimit(limit, (0, 0))
    return set()


# ── Linux ──

NO_NEW_PRIVS, CAPABILITIES_3 = 38, 0x20080522       # linux/prctl.h, linux/capability.h
READ_FILE, READ_DIR = 4, 8                          # linux/landlock.h

# System calls that no parser makes, by their number on x86-64 and on ARM64, which does without the oldest ones.
NEVER = {
    # programs, and other programs
    "execve": (59, 221), "execveat": (322, 281), "fork": (57, None), "vfork": (58, None), "ptrace": (101, 117), "process_vm_readv": (310, 270),
    "process_vm_writev": (311, 271), "kill": (62, 129), "tkill": (200, 130), "rt_sigqueueinfo": (129, 138), "rt_tgsigqueueinfo": (297, 240), "kcmp": (312, 272),
    "shmget": (29, 194), "shmat": (30, 196), "shmctl": (31, 195), "msgget": (68, 186), "msgsnd": (69, 189), "msgrcv": (70, 188), "msgctl": (71, 187),
    "semget": (64, 190), "semop": (65, 193), "semctl": (66, 191), "semtimedop": (220, 192), "mq_open": (240, 180), "mq_unlink": (241, 181),
    # the network, and every other kind of socket
    "socket": (41, 198), "socketpair": (53, 199),
    # changes to files, some of which Landlock does not look at
    "creat": (85, None), "truncate": (76, 45), "mkdir": (83, None), "mkdirat": (258, 34), "rmdir": (84, None), "unlink": (87, None), "unlinkat": (263, 35),
    "rename": (82, None), "renameat": (264, 38), "renameat2": (316, 276), "link": (86, None), "linkat": (265, 37), "symlink": (88, None), "symlinkat": (266, 36),
    "mknod": (133, None), "mknodat": (259, 33), "chmod": (90, None), "fchmod": (91, 52), "fchmodat": (268, 53), "chown": (92, None), "fchown": (93, 55),
    "lchown": (94, None), "fchownat": (260, 54), "utime": (132, None), "utimes": (235, None), "futimesat": (261, None), "utimensat": (280, 88),
    "setxattr": (188, 5), "lsetxattr": (189, 6), "fsetxattr": (190, 7), "removexattr": (197, 14), "lremovexattr": (198, 15), "fremovexattr": (199, 16),
    "inotify_init": (253, None), "inotify_init1": (294, 26), "fanotify_init": (300, 262), "open_by_handle_at": (304, 265),
    # parts of the system where holes have been found again and again
    "bpf": (321, 280), "perf_event_open": (298, 241), "userfaultfd": (323, 282), "keyctl": (250, 219), "add_key": (248, 217), "request_key": (249, 218),
    "unshare": (272, 97), "setns": (308, 268), "mount": (165, 40), "umount2": (166, 39), "pivot_root": (155, 41), "chroot": (161, 51)}
# From this one on, the numbers are the same everywhere, and they are answered as in Linux 5.0, which did not have them: io_uring, which can do most of the
# above by itself, clone3 and whatever comes next. The C libraries know how to do without.
FIRST_NEW = 424
WRITING = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC
CLONE_THREAD = 0x10000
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
    """Only those folders can be read, and nothing written: docs.kernel.org/userspace-api/landlock.html. As that page says, each version adds things to ask for."""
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
    column, name, seccomp = ARCHITECTURES[os.uname().machine, ctypes.sizeof(ctypes.c_void_p)]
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
        """These calls are allowed only if one of their arguments passes the test."""
        if numbers[column] is None:
            return []
        return [step(equal, numbers[column], 0, 4), step(load, 16 + 8 * argument), step(*test), step(answer, allow), step(answer, refuse)]
    return b"".join([
        step(load, 4), step(equal, architecture, 1), step(answer, refuse),          # on x86-64, the numbers of 32 bits mean something else
        step(load, 0), step(at_least, FIRST_NEW, 0, 1), step(answer, unknown),
        *(s for numbers in NEVER.values() if numbers[column] is not None for s in (step(equal, numbers[column], 0, 1), step(answer, refuse))),
        *unless((2, None), 1, any_bit, WRITING, 1, 0), *unless((257, 56), 2, any_bit, WRITING, 1, 0),      # open, openat
        *unless((56, 220), 0, any_bit, CLONE_THREAD, 0, 1),                         # clone: threads, not processes
        *unless((234, 131), 0, equal, pid, 0, 1),                                   # tgkill: how a process ends itself when something is very wrong
        *unless((302, 261), 0, equal, 0, 0, 1),                                     # prlimit64: its own limits
        step(answer, allow)])


# ── macOS ──

# What browsers use. The second line is what the first one leaves out, according to Firefox. Names and sizes of files can still be asked for.
PROFILE = """(version 1)
(deny default)
(deny process-info* nvram* iokit-get-properties)
(allow process-info-pidinfo (target self))
(allow signal (target self))
(allow sysctl-read)
(allow file-read-metadata)
(allow file-read* %s)"""


def _sandbox():
    lib, readable = ctypes.CDLL(None), folders()
    lib.sandbox_init_with_parameters.argtypes = ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_char_p)
    profile = PROFILE % " ".join(f'(subpath (param "{i}"))' for i in range(len(readable)))
    named = [x for i, folder in enumerate(readable) for x in (str(i).encode(), os.fsencode(folder))]
    if lib.sandbox_init_with_parameters(profile.encode(), 0, (ctypes.c_char_p * (len(named) + 1))(*named), ctypes.byref(ctypes.c_char_p())):
        raise OSError("this system does not take the profile")
    return {READ, WRITE, NETWORK, PROGRAMS}


# ── Windows ──

ADJUST_PRIVILEGES, ADJUST_DEFAULT, INTEGRITY_LEVEL, INTEGRITY = 0x20, 0x80, 25, 0x20        # winnt.h
NO_GUI_CALLS = 4            # ProcessSystemCallDisablePolicy
REMOVED = 4                 # SE_PRIVILEGE_REMOVED
UNTRUSTED = struct.pack("<BB6sI", 1, 1, b"\0\0\0\0\0\x10", 0)       # S-1-16-0, the lowest level, the one of the pages in Chrome


def _lower():
    """Below the level of every file and program of the user, which it can then read, but not change."""
    kernel, security = (ctypes.WinDLL(name, use_last_error=True) for name in ("kernel32", "advapi32"))
    ctypes.WinDLL("user32")         # what reads encrypted PDFs needs it, and it cannot be loaded after this
    kernel.SetProcessMitigationPolicy(NO_GUI_CALLS, struct.pack("I", 1), 4)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    token, level = ctypes.c_void_p(), ctypes.create_string_buffer(UNTRUSTED)
    if not security.OpenProcessToken(ctypes.c_void_p(kernel.GetCurrentProcess()), ADJUST_PRIVILEGES | ADJUST_DEFAULT, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    # Every privilege, such as turning off the computer, but 23: without that one it could not reach its own modules in some folders.
    privileges = [n for n in range(2, 37) if n != 23]
    security.AdjustTokenPrivileges(token, False, struct.pack(f"I{3 * len(privileges)}I", len(privileges), *(x for n in privileges for x in (n, 0, REMOVED))), 0, None, None)
    label = struct.pack("PI4x", ctypes.addressof(level), INTEGRITY)
    done, error = security.SetTokenInformation(token, INTEGRITY_LEVEL, label, len(label)), ctypes.get_last_error()
    kernel.CloseHandle(token)
    if not done:
        raise ctypes.WinError(error)
    return {WRITE, PROGRAMS}
