"""What runs in the process of SearXNG: python -I searxng_run.py FOLDER

It serves SearXNG as any web server would, unmodified, and says where on its standard output: "PORT KEY". Only addresses that start
with that key get an answer, so no web page or other program uses it by accident. And it ends when its standard input closes: the
system does that however Miga ends, so nothing is left running, and it is the same on Windows, macOS and Linux.
"""
import contextlib
import logging
import os
import secrets
import signal
import sqlite3
import sys
import threading
import types
import warnings


class Disposable(sqlite3.Connection):
    """SearXNG notes down cookies and the like while an engine answers, and waits for the disk up to six times. With a busy disk the
    engine ran out of time. Nothing would be lost: Miga deletes those notes at every start."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.execute("PRAGMA synchronous=OFF")


def pretend(name, **has):
    sys.modules[name] = module = types.ModuleType(name)
    vars(module).update(has)


def read_ahead():
    """What the first search would read from the disk while the time of its engines runs: with a cold and busy disk it was more than 3 s of 4."""
    import babel
    import certifi
    import curl_cffi._wrapper
    block = bytearray(1 << 20)          # the library has 39 MB: 0.04 s if they are in memory already, 0.15 s if they are not
    for path in (curl_cffi._wrapper.__file__, certifi.where(), os.path.join(os.path.dirname(babel.__file__), "global.dat")):
        with open(path, "rb", buffering=0) as f:
            while f.readinto(block):
                pass


def only_with(key, app):
    def door(environ, start_response):
        given, _, path = environ["PATH_INFO"][1:].partition("/")
        if given != key:
            start_response("403 Forbidden", [("Content-Length", "0")])
            return []
        environ["SCRIPT_NAME"], environ["PATH_INFO"] = f"/{key}", f"/{path}"
        return app(environ, start_response)
    return door


def main(folder):
    signal.signal(signal.SIGINT, signal.SIG_IGN)        # Ctrl+C reaches every program of a terminal; Miga decides
    # The pipes to Miga move to other numbers: what SearXNG prints is not the answer, and on Windows a library that loads while
    # somebody reads the standard input may wait for it forever.
    miga, answer, nothing = os.dup(0), os.dup(1), os.open(os.devnull, os.O_RDWR)
    os.dup2(nothing, 0)
    try:
        os.dup2(2, 1)
    except OSError:         # a service may have no standard error
        os.dup2(nothing, 1)

    # For every engine it has asked, and every connection that failed, its network library wakes up ten times a second until it ends. This lets
    # Linux delay the timers by up to half a second, so all of that happens at once and twice a second. What arrives does not wait.
    with contextlib.suppress(OSError), open("/proc/self/timerslack_ns", "w") as f:
        f.write("500000000")
    if sys.platform == "win32":
        pretend("pwd")      # only the text of an error needs it
    # Otherwise it asks git which version it is, and a Mac without git offers to install it.
    version = os.path.basename(folder)[:9]
    pretend("searx.version_frozen", VERSION_STRING=version, VERSION_TAG=version, DOCKER_TAG=version,
            GIT_URL="https://github.com/searxng/searxng", GIT_BRANCH="master")
    sqlite3.Connection = Disposable
    logging.getLogger("searx.botdetection").setLevel(logging.CRITICAL)      # not in use, and it complains that nobody configured it
    logging.getLogger("werkzeug").setLevel(logging.ERROR)                   # it would write down every search
    sys.path.insert(0, folder)
    import yaml
    # Its settings are 3,500 lines of YAML, and reading them was a quarter of the time it takes to open. The same library has a reader in C, nine times faster.
    yaml.SafeLoader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    from searx.webapp import app
    from werkzeug.serving import make_server        # the one SearXNG brings: half the memory of the one in its container

    read_ahead()
    warnings.filterwarnings("ignore", message=r"\s*Proactor event loop")       # on Windows curl_cffi opens one more thread, and says so in the log
    key = secrets.token_urlsafe(24)
    server = make_server("127.0.0.1", 0, only_with(key, app), threaded=True)
    threading.Thread(target=server.serve_forever, args=(3600,), daemon=True).start()
    with contextlib.suppress(OSError):      # Miga may have ended meanwhile
        os.write(answer, f"{server.port} {key}\n".encode())
    os.close(answer)
    os.read(miga, 1)
    os._exit(0)


if __name__ == "__main__":
    main(sys.argv[1])
