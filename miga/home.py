"""Where Miga keeps what it writes when it runs without Docker, and its settings.

  ~/.miga/                 or the folder in MIGA_HOME
    .env                   settings, the same as for Docker (see .env.example)
    bin/miga               the command
    app/VERSION/           Miga and the Python packages it needs
    searxng/COMMIT/        SearXNG as its authors publish it, unmodified
    searxng/temp-.../      its notes, only while Miga runs
    data/                  the cache
    log/                   what the service prints
"""
import contextlib
import os
import shlex
import shutil
import sys
import urllib.request
from pathlib import Path


def _home():
    if said := os.environ.get("MIGA_HOME"):
        return Path(said).absolute()
    app = Path(sys.prefix).parent       # the installed one knows where it is, whoever starts it
    return app.parent if app.name == "app" and (app / "current").exists() else Path.home() / ".miga"


HOME = _home()
BIN, APP, SEARXNG, DATA, LOG = (HOME / name for name in ("bin", "app", "searxng", "data", "log"))
# As people write them, and as the service reads them. In the container, compose.yml does this.
SETTINGS = {"MIGA_BIND": "LISTEN", "MIGA_PORT": "PORT", "MIGA_HOSTS": "HOSTS", "MIGA_ENGINES": "ENGINES", "MIGA_CACHE_HOURS": "CACHE_HOURS",
            "MIGA_ARCHIVE": "ARCHIVE", "MIGA_REDDIT": "REDDIT", "MIGA_CONTACT": "CONTACT",
            "MIGA_SEARXNG_URL": "SEARXNG_URL", "MIGA_BROWSER": "MIGA_BROWSER"}       # BROWSER alone already means something else in Linux


# Asks a program of this computer. Many have a proxy set, in the system or in the terminal, which would look for it somewhere else.
ask = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


def written():
    """The settings in .env."""
    try:
        lines = (HOME / ".env").read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return {}
    pairs = (line.split(" #")[0].partition("=") for line in lines if "=" in line and not line.lstrip().startswith("#"))
    return {name.strip(): value.strip().strip("\"'") for name, _, value in pairs}


def load():
    """Hands the settings to the service. It has to go before importing it: its modules read them once. What the environment says wins."""
    said = {**written(), **os.environ}
    for name, inside in SETTINGS.items():
        if said.get(name):
            os.environ.setdefault(inside, said[name])
    os.environ.setdefault("DATA_DIR", str(DATA))


def change(name, value):
    """Writes one setting and leaves the rest of the file as it is."""
    path = HOME / ".env"
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    new = path.with_name(".env.new")
    new.write_text("\n".join([line for line in lines if line.partition("=")[0].strip() != name] + [f"{name}={value}"]) + "\n", encoding="utf-8")
    new.replace(path)


def address():
    said = {**written(), **os.environ}
    host = (said.get("MIGA_BIND") or "127.0.0.1").split(",")[0]
    return f"http://{'127.0.0.1' if host == '0.0.0.0' else host}:{said.get('MIGA_PORT') or 8890}"


def typed():
    """What to write in a terminal to call Miga: it is not in the PATH, unless somebody puts it there."""
    here = BIN / "miga"
    if (found := shutil.which("miga")) and Path(found).with_suffix("") == here:
        return "miga"
    with contextlib.suppress(ValueError):
        short = str(here.relative_to(Path.home()))
        if shlex.quote(Path(short).as_posix()) == Path(short).as_posix():
            return str(Path("~", short))
    return "& '" + str(here).replace("'", "''") + "'" if os.name == "nt" else shlex.quote(str(here))


def private(folder):
    """Creates a folder that only its owner can look into: the cache tells what was searched and read."""
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        folder.chmod(0o700)
    return folder
