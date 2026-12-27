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
import socket
import sqlite3
import sys
import threading
import time
import types
import warnings

READ_S = .004       # an engine that is told something needs longer than this to answer
SLEPT_S = 5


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


def slept():
    """Seconds that this computer has slept: what a clock that goes on meanwhile is ahead of one that stops. Nobody sets these, as they do with the time."""
    if sys.platform == "win32":
        import ctypes
        kernel, awake = ctypes.windll.kernel32, ctypes.c_ulonglong()
        kernel.GetTickCount64.restype = ctypes.c_ulonglong
        kernel.QueryUnbiasedInterruptTime(ctypes.byref(awake))
        return kernel.GetTickCount64() / 1e3 - awake.value / 1e7
    goes_on, stops = (time.CLOCK_MONOTONIC_RAW, time.CLOCK_UPTIME_RAW) if sys.platform == "darwin" else (time.CLOCK_BOOTTIME, time.CLOCK_MONOTONIC)
    return time.clock_gettime(goes_on) - time.clock_gettime(stops)


def way_out():
    """The addresses from which this computer would go out. Nothing is sent: the system only looks at its routes, for two addresses that are nobody's."""
    for family, there in (socket.AF_INET, "192.0.2.1"), (socket.AF_INET6, "2001:db8::1"):
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as s:
                s.connect((there, 9))
                yield s.getsockname()[0]
        except OSError:
            yield None


def keep_connections():
    """A connection to an engine lasts as long as this process, instead of the two minutes of curl: opening another took 0.4 s with Yandex and 0.2 s with Yahoo.
    Some servers close theirs sooner, and with HTTP/2 curl may notice only when it asks: then the question goes out again. After a sleep, or on another
    network, they are dead and nothing says so: every search waited for them in vain. Then they are not used again."""
    from curl_cffi import AsyncSession, CurlECode, CurlInfo, CurlOpt
    from curl_cffi.requests.exceptions import ConnectionError, HTTPError, Timeout
    start, ask = AsyncSession.__init__, AsyncSession.request

    def lasting(self, **k):
        start(self, **k)
        # A small packet every 30 s: many routers forget a connection where nothing has passed for some minutes. With three in a row lost, 5 s apart, it is given up.
        self.curl_options = {CurlOpt.MAXAGE_CONN: 900, CurlOpt.TCP_KEEPALIVE: 1, CurlOpt.TCP_KEEPIDLE: 30, CurlOpt.TCP_KEEPINTVL: 5, CurlOpt.TCP_KEEPCNT: 3, **self.curl_options}
        self.curl_infos = [CurlInfo.NUM_CONNECTS]
        self.since = slept(), [*way_out()]

    async def request(self, *a, **k):
        before, out = self.since
        if slept() - before > SLEPT_S or [*way_out()] != out:
            raise ConnectionError("this computer slept, or is on another network")      # SearXNG closes this client and asks with a new one
        try:
            return await ask(self, *a, **k)
        except (HTTPError, Timeout) as e:
            r = e.response
            if r is None or r.infos.get(CurlInfo.NUM_CONNECTS) != 0 or r.status_code:      # it was not an old one, or the engine did answer
                raise
            if isinstance(e, Timeout):
                await self.aclose()         # it may be dead, and curl would go on using it: SearXNG opens another client
                raise
            # An engine that hangs up on a question has read it, and must not get it twice: that takes a trip there and back. With a connection that was
            # closed before, it fails without leaving this computer: in 0.3 ms, and 3.6 the longest of 150.
            if e.code != CurlECode.HTTP2 or r.elapsed.total_seconds() > READ_S:
                raise
            return await ask(self, *a, **k)
    AsyncSession.__init__, AsyncSession.request = lasting, request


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
    keep_connections()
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
