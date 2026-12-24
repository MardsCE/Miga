"""What the installers call once Miga is in its folder, and how it leaves again."""
import compileall
import contextlib
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import sysconfig
import tempfile
import time
from pathlib import Path

from . import agents, background, home, searxng


def free_port():
    """The port of the settings or, if another program has it, the next free one, which is written down."""
    first = int({**home.written(), **os.environ}.get("MIGA_PORT") or 8890)
    for port in range(first, min(first + 20, 65536)):
        with socket.socket() as s:
            s.settimeout(1)
            if s.connect_ex(("127.0.0.1", port)):
                break
    else:
        raise background.Problem(f"ports {first} to {port} are all taken. Put a free one in {home.HOME / '.env'}: MIGA_PORT=...")
    if port != first:
        home.change("MIGA_PORT", port)
        print(f"! Another program uses port {first}, so Miga takes {port} (written in {home.HOME / '.env'})")


def command():
    """Puts `miga` in a place that stays the same from one version to the next, since agents write it down."""
    home.private(home.HOME)
    home.BIN.mkdir(exist_ok=True)
    name = "miga.exe" if background.WINDOWS else "miga"
    ours, there = Path(sys.executable).parent / name, home.BIN / name
    if background.WINDOWS:
        old = there.with_suffix(".old.exe")
        old.unlink(missing_ok=True) if not _busy(old) else None
        if there.exists():
            there.replace(old)      # one that is running can be renamed, but not written over
        shutil.copy2(ours, there)
    else:
        new = there.with_name("miga.new")
        new.unlink(missing_ok=True)
        new.symlink_to(ours)
        new.replace(there)
    return there


def _busy(path):
    try:
        with open(path, "r+b"):
            return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


def compiled():
    """Otherwise the first start, and the first page, would wait for it. uv can do it, but it takes ten times longer: it opens a Python for each core."""
    # The tests of other libraries are of no use here, and on Windows one of them would greet whoever installs with a warning.
    compileall.compile_dir(sysconfig.get_path("purelib"), quiet=2, workers=min(8, os.cpu_count() or 1), rx=re.compile(r"[\\/]tests?[\\/]"))
    compileall.compile_dir(os.path.join(sysconfig.get_path("stdlib"), "encodings"), quiet=2)        # what reads the pages needs them, and could not save them


def from_docker():
    """The version before this one ran in Docker. It is stopped, so that this one can take its address. Returns two functions: one deletes it
    for good, the other starts it again."""
    file = home.HOME / "compose.yml"
    if not shutil.which("docker"):
        return lambda: None, lambda: None
    if file.exists():
        which = ("--project-directory", str(home.HOME), "-f", str(file))
    elif "-" in background._run("docker", "ps", "--filter", "label=com.docker.compose.project=miga", "--format",
                                '{{.Label "com.docker.compose.project.config_files"}}', check=False).stdout.split():
        which = "-p", "miga"        # on Windows the file went through a pipe, and Docker writes down a dash
    else:
        return lambda: None, lambda: None

    def compose(*command):
        return background._run("docker", "compose", *which, *command, check=False, wait=120).returncode == 0
    if not compose("stop"):
        print(f"! There is a Miga in Docker, which does not answer now. When it does, delete that one: docker compose {shlex.join(which)} down --volumes --rmi all")
        return lambda: None, lambda: None

    def forget():
        if compose("down", "--volumes", "--rmi", "all"):
            print("✓ The version that ran in Docker is gone, and so are its images")
        for name in ("compose.yml", "install.sh"):
            (home.HOME / name).unlink(missing_ok=True)
    return forget, lambda: compose("start")


def rehearse():
    """Opens this version for a moment at another address, with SearXNG and all, while the one before it is still at work. If it does not work on
    this computer, nothing has been touched."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    home.private(home.HOME)
    with tempfile.TemporaryDirectory(prefix="tmp.", dir=home.HOME, ignore_cleanup_errors=True) as d, open(Path(d) / "said", "w+b") as said:
        service = subprocess.Popen(background.miga("serve", "--watched"), stdin=subprocess.DEVNULL, stdout=said, stderr=said,
                                   env={**os.environ, "MIGA_PORT": str(port), "MIGA_BIND": "127.0.0.1", "DATA_DIR": d},
                                   creationflags=subprocess.CREATE_NO_WINDOW if background.WINDOWS else 0)
        try:
            end = time.monotonic() + 90
            while not background.answers(f"http://127.0.0.1:{port}"):
                if service.poll() is not None or time.monotonic() > end:
                    said.seek(0)
                    raise background.Problem(f"it does not work on this computer. What it says: {said.read().decode(errors='replace')[-1000:] or 'nothing'}")
                time.sleep(0.1)
        finally:
            service.terminate()
            try:
                service.wait(15)
            except subprocess.TimeoutExpired:
                service.kill()
                service.wait()


def older():
    """Deletes the other versions, except what is still open, and the downloads that somebody cut halfway."""
    here = Path(sys.prefix)
    for cut in home.HOME.glob("tmp.*"):
        if cut.stat().st_mtime < time.time() - 3600:
            shutil.rmtree(cut, ignore_errors=True)
    if here.parent == home.APP:
        for other in [*home.APP.iterdir(), *home.SEARXNG.glob("[0-9a-f]*")]:
            if other not in (here, home.SEARXNG / searxng.COMMIT) and other.is_dir():
                shutil.rmtree(other, ignore_errors=True)


def lean():
    """Half of what comes with Python is for other things: drawing windows, building programs, installing packages. Only from the one that is ours."""
    base, lib = Path(sys.base_prefix).resolve(), Path(os.__file__).resolve().parent
    if home.HOME.resolve() not in base.parents:
        return
    unused = [base / "include", base / "libs", base / "share", base / "tcl", *base.glob("lib/*tcl*"), *base.glob("lib/tk*"), *base.glob("DLLs/t[ck]*"), *base.glob("DLLs/_tkinter*"),
              *lib.glob("lib-dynload/_tkinter*"), *lib.glob("site-packages/pip*"), *(lib / name for name in ("ensurepip", "idlelib", "test", "tkinter", "turtledemo"))]
    # On Linux there is a second copy of all of Python, for programs that carry it inside. If this process does not use it, none of ours does.
    if sys.platform == "linux" and "libpython" not in Path("/proc/self/maps").read_text():
        unused += base.glob("lib/libpython*")
    for path in unused:
        shutil.rmtree(path, ignore_errors=True) if path.is_dir() and not path.is_symlink() else _discard(path)


def _discard(path):
    with contextlib.suppress(OSError):
        path.unlink()


def works():
    """A real search: that it runs does not tell whether this network is allowed to search."""
    url = home.address()
    try:
        with home.ask(f"{url}/search?q=wikipedia&limit=3", timeout=60) as r:
            found = json.load(r)["results"]
    except (OSError, ValueError, KeyError):
        found = None
    print(f"✓ Miga is searching at {url}" if found else
          f"! Miga is running, but the search engines are not answering this network right now. Details: {url}/health")


def before():
    """The Python of the version that was in use, if there is one, or None."""
    with contextlib.suppress(OSError):
        there = Path((home.APP / "current").read_text(encoding="utf-8"))
        python = there / Path(sys.executable).relative_to(sys.prefix)
        return python if python.exists() and there != Path(sys.prefix) else None


def setup():
    # What may fail goes first, while the version before it is still at work.
    compiled()
    if not {**home.written(), **os.environ}.get("MIGA_SEARXNG_URL"):
        try:
            searxng.install()
        except searxng.Unavailable as e:
            raise background.Problem(f"SearXNG: {e}") from None
    rehearse()
    old = before()
    if background.pid() is not None:
        background.stop()
    home.private(home.APP)
    (home.APP / "current").write_text(sys.prefix, encoding="utf-8")
    forget, bring_back = from_docker()
    try:
        if background.answers():
            raise background.Problem(f"another Miga is running at {home.address()}, maybe in Docker. Stop it first: docker compose -p miga down")
        free_port()
        note = background.register()
        background.start()
    except BaseException:
        with contextlib.suppress(background.Problem):
            background.stop()
        background.unregister()
        if old:
            (home.APP / "current").write_text(str(old.parent.parent), encoding="utf-8")
            background._run(str(old), "-I", "-m", "miga", "start", check=False, wait=90)
        bring_back()
        raise
    command()
    forget()
    works()
    if note:
        print(f"! {note}")
    older()
    lean()
    agents.renew(home.address())


OURS = ("app", "bin", "data", "log", "python", "searxng", "lock", "pid", ".env", ".previous", ".plugins")


def uninstall(force=False):
    # First, because what they had before is written here.
    if agents.touched() and not agents.disconnect(["all"]) and not force:
        raise background.Problem(f"Miga is still here, because it holds what that agent had before. To delete it all the same: {home.typed()} uninstall --force")
    background.stop()
    background.unregister()
    # What is ours and not the whole folder: somebody may have pointed MIGA_HOME at one that holds other things.
    ours = [*OURS, *(p.name for p in home.HOME.glob("tmp.*"))]
    if background.WINDOWS:      # nobody can delete the program that is running, so another one does it in a moment
        names = ",".join(f"'{n}'" for n in ours)
        delete = (f"Start-Sleep 2; foreach ($n in {names}) {{ Remove-Item -Recurse -Force -ErrorAction SilentlyContinue -LiteralPath (Join-Path $env:MIGA_GONE $n) }}; "
                  "[IO.Directory]::Delete($env:MIGA_GONE)")
        subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", delete], env={**os.environ, "MIGA_GONE": str(home.HOME)}, cwd=Path.home(),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        for name in ours:
            path = home.HOME / name
            shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            home.HOME.rmdir()
    print(f"✓ Miga is gone, with its files in {home.HOME}")
