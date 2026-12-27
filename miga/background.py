"""Keeps Miga running without Docker: it starts with the computer or the session, and again if it fails. Nothing here needs an administrator.

  Linux     a systemd service of the user
  macOS     a LaunchAgent
  Windows   an entry in the user's Run key. Nobody there restarts what fails, so a small process with no window watches over it
  the rest  (Linux without systemd) the same watcher, opened by `miga start` or by the first agent that calls `miga stdio`
"""
import contextlib
import os
import plistlib
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape

from . import home, process

NAME = "miga"
LABEL = "io.github.mardsce.miga"
WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
UNIT = """\
[Unit]
Description=Miga: web search and page reading for AI agents
Documentation=https://github.com/MardsCE/miga

[Service]
ExecStart={command}
Restart=on-failure
RestartSec=2
MemoryMax=3G
OOMPolicy=continue
UMask=0077

[Install]
WantedBy=default.target
"""


class Problem(Exception):
    """What went wrong, for the person at the keyboard."""


def python(window=True):
    """The Python that runs this. On Windows there is another one that opens no window."""
    quiet = Path(sys.executable).with_name("pythonw.exe")
    return str(quiet if WINDOWS and not window and quiet.exists() else sys.executable)


def miga(*args, window=True):
    """What runs this same Miga. With -I, because otherwise Python would look for it first in the folder where it is started, and in PYTHONPATH."""
    return [python(window), "-I", "-m", "miga", *args]


def answers(url=None, wait=0.0):
    """Whether Miga, and not another program, answers at the address; it is given `wait` seconds to start."""
    end = time.monotonic() + wait
    while True:
        with contextlib.suppress(OSError, ValueError):
            with home.ask(url or home.address(), timeout=5) as r:
                return r.read(200).startswith(b"Miga is running")
        if time.monotonic() >= end:
            return False
        time.sleep(0.2)


# ── One at a time ──
class Turn:
    """Held by whoever runs the service, for as long as it lives: the system lets go of it however the process ends. So a pid written
    while nobody holds it is an old one, and may be another program by now."""

    def __init__(self):
        self.file = None

    def take(self):
        home.private(home.HOME)
        f = open(home.HOME / "lock", "a+b")
        try:
            if WINDOWS:
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self.file = f
        return True

    def leave(self):
        if self.file:
            self.file.close()
            self.file = None


def pid():
    """Of the running service, or None."""
    turn = Turn()
    if turn.take():
        turn.leave()
        return None
    with contextlib.suppress(OSError, ValueError):
        return int((home.HOME / "pid").read_text())


@contextlib.contextmanager
def the_only_one():
    turn = Turn()
    if not turn.take():
        raise Problem("Miga is already running")
    try:
        (home.HOME / "pid").write_text(str(os.getpid()))
        yield
    finally:
        turn.leave()


# ── Who starts it ──
def _run(*command, check=True, wait=60):
    """No answer in `wait` seconds is a failure like any other: nobody should be left looking at an installer that does nothing."""
    try:
        r = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, text=True, errors="replace", timeout=wait,
                           creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)
    except subprocess.TimeoutExpired:
        r = subprocess.CompletedProcess(command, 1, "", f"no answer in {wait} seconds")
    if check and r.returncode:
        raise Problem(f"{' '.join(command[:3])}: {(r.stderr or r.stdout).strip()[:300]}")
    return r


def _systemd():
    """Whether there is a systemd of this user to talk to. Over ssh or su it may be there without the variable that leads to it."""
    if not shutil.which("systemctl"):
        return False
    os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    return _run("systemctl", "--user", "show-environment", check=False).returncode == 0


def _unit():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd/user" / f"{NAME}.service"


def _agent():
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def _registered():
    """The unit or agent, if it is of this Miga and not of another one in another folder."""
    if not WINDOWS:
        file = _agent() if MAC else _unit()
        with contextlib.suppress(OSError):
            text = file.read_text(encoding="utf-8")
            if (escape(str(home.HOME)) if MAC else _quoted(str(home.HOME))[:-1]) in text:
                return file


def _quoted(s):
    """For a systemd unit, where % and $ mean something."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def register():
    """From now on it starts by itself, unless MIGA_AUTOSTART=0. Returns what a person should know about it, if anything."""
    home.private(home.LOG)
    if {**home.written(), **os.environ}.get("MIGA_AUTOSTART") == "0":
        return unregister()
    if WINDOWS:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(miga("watch", window=False)))
    elif MAC:
        _agent().parent.mkdir(parents=True, exist_ok=True)
        log = str(home.LOG / "miga.log")
        _agent().write_bytes(plistlib.dumps({
            "Label": LABEL, "ProgramArguments": miga("serve"), "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}, "ThrottleInterval": 5,
            "Umask": 0o077, "StandardOutPath": log, "StandardErrorPath": log,
            "SoftResourceLimits": {"NumberOfFiles": 4096}}))        # it is 256 otherwise
    elif _systemd():
        _unit().parent.mkdir(parents=True, exist_ok=True)
        _unit().write_text(UNIT.format(command=" ".join(map(_quoted, miga("serve")))), encoding="utf-8")
        _run("systemctl", "--user", "daemon-reload")
        _run("systemctl", "--user", "enable", NAME)
        # Without this it would wait for somebody to log in, and stop when they leave.
        if _run("loginctl", "enable-linger", check=False).returncode:
            return "It runs while you are logged in. To have it always: sudo loginctl enable-linger " + (os.environ.get("USER") or "YOUR_USER")
    else:
        return f"This system has no systemd: after a restart, Miga starts with the first agent that uses `miga stdio`, or with: {home.typed()} start"


def unregister():
    if WINDOWS:
        import winreg
        with contextlib.suppress(FileNotFoundError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
            if str(home.HOME) in winreg.QueryValueEx(key, NAME)[0]:
                winreg.DeleteValue(key, NAME)
    elif MAC and _registered():
        _agent().unlink()
    elif _registered():
        if _systemd():
            _run("systemctl", "--user", "disable", NAME, check=False)
        _unit().unlink()
        if _systemd():
            _run("systemctl", "--user", "daemon-reload", check=False)


def start():
    """Starts it if it is not running, and waits until it answers."""
    if answers():
        return
    if MAC and _registered():
        where = f"gui/{os.getuid()}"
        if _run("launchctl", "bootstrap", where, str(_agent()), check=False).returncode:       # it was loaded already
            _run("launchctl", "kickstart", f"{where}/{LABEL}")
    elif _registered() and _systemd():
        _run("systemctl", "--user", "reset-failed", NAME, check=False)
        _run("systemctl", "--user", "start", NAME)
    elif pid() is None:
        alone()
    if not answers(wait=60):
        raise Problem(f"it does not answer at {home.address()}. What it says: {told()}")


def alone():
    """Opens the watcher as a process that outlives this one, its terminal and the agent that called it."""
    def go(**how):
        subprocess.Popen(miga("watch", window=False), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, cwd=home.HOME, **how)
    if not WINDOWS:
        return go(start_new_session=True)
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        go(creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB)      # some agents end, with them, everything that they started
    except OSError:         # and some do not let anything out of that
        go(creationflags=flags)


def stop():
    if MAC and _registered():
        _run("launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}", check=False)
    elif _registered() and _systemd():
        _run("systemctl", "--user", "stop", NAME, check=False)
    if (it := pid()) and it != os.getpid():
        with contextlib.suppress(OSError):
            os.kill(it, 15)
    end = time.monotonic() + 15
    while pid() is not None:
        if time.monotonic() > end:
            raise Problem("it does not stop")
        time.sleep(0.1)


def told(lines=5):
    """The last thing the service wrote."""
    log = home.LOG / "miga.log"
    if log.exists():
        text = log.read_text(encoding="utf-8", errors="replace")
    elif shutil.which("journalctl"):
        text = _run("journalctl", "--user", "-u", NAME, "-n", str(lines), "-o", "cat", "--no-pager", check=False).stdout
    else:
        text = ""
    return "\n".join(text.splitlines()[-lines:]) or "nothing"


def watch():
    """Runs the service and opens it again when it fails, waiting longer each time. It ends when the service ends well."""
    log = home.private(home.LOG) / "miga.log"
    if log.exists() and log.stat().st_size > 5 << 20:
        log.replace(log.with_suffix(".old"))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))       # so that being told to stop also reaches the service
    process.take_along()        # on Windows nobody is told: it just ends, and the service with it
    wait = 1
    with the_only_one(), open(log, "ab") as out:
        while True:
            began = time.monotonic()
            child = subprocess.Popen(miga("serve", "--watched"), stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                     creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)
            try:
                if child.wait() == 0:
                    return
            finally:
                if child.poll() is None:
                    child.terminate()
                    child.wait(15)
            wait = 1 if time.monotonic() - began > 60 else min(wait * 2, 60)
            time.sleep(wait)
