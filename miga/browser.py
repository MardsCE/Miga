"""Draws the pages that are empty until their JavaScript runs, with the Chrome, Edge or Brave that is already on the machine.

Off unless MIGA_BROWSER says otherwise. The user's own browser is never touched: this is another process, without a window and with an
empty profile that is deleted afterwards.

A page that runs code is not trusted with anything. The browser keeps its own sandbox and is left without network: each file that a page asks for
is downloaded here, like any other, or refused. It is driven through a pipe that nobody else can reach, and it closes when that pipe does, however
this process ends. It does not hide what it is, and a site that asks for proof of being a person is left alone.
"""
import asyncio
import base64
import contextlib
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

USER_AGENT = "agent-page-reader/0.1 (self-hosted)"
PAGE_S = 12.0           # what a page may take, apart from opening the browser
ENOUGH_S = 10.0         # at this point its text is taken as it is
START_S = 15.0
TURN_S = 30.0           # what a page waits while others are drawn
REST_S = 30             # without pages, it closes
QUIET_S, STILL_S = 0.5, 3       # the text of a page is finished when it has not changed for this long: with nothing left to download, or anyway
POLL_S = 0.1
LITTLE, ENOUGH = 1000, 200      # characters: with little text it may only be waiting for its data, and with less than enough it is still drawing
MAX_BYTES = 30_000_000  # what a page may download
MAX_FILES = 1000        # and how many files: one made on purpose asked for 17,000 in six seconds
MAX_HTML = 3_000_000
AT_ONCE = 16            # files on their way
MAX_SAID, MAX_SAID_PAGE = 20_000_000, 60_000_000        # what the browser may tell: a page can also send, and what it sends comes in there
OLD_DAYS = 90           # browsers are corrected every few weeks
MEMORY = 1536 << 20     # of each process, where the system can limit it
SKIP = ("Image", "Media", "Font", "Ping")       # nothing of this is text
# Nor of this: who is counting the visits, and who checks that they are people, which is not for a program to answer.
STRANGERS = re.compile(r"^https?://([^/]*\.)?(googletagmanager\.com|google-analytics\.com|analytics\.google\.com|doubleclick\.net|googlesyndication\.com|hotjar\.com"
                       r"|connect\.facebook\.net|nr-data\.net|newrelic\.com|hcaptcha\.com|recaptcha\.net|challenges\.cloudflare\.com"
                       r"|google\.com/recaptcha|gstatic\.com/recaptcha)([:/]|$)", re.I)

PROGRAMS = {
    "win32": [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe"],
    "darwin": [f"{name}.app/Contents/MacOS/{name}" for name in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")],
    "linux": ["google-chrome", "google-chrome-stable", "microsoft-edge", "microsoft-edge-stable", "brave-browser", "brave", "chromium"]}

FLAGS = [
    "--headless=new", "--remote-debugging-pipe", "--no-startup-window", "--window-size=1280,3000", "--no-first-run", "--no-default-browser-check", "--mute-audio", "--disable-gpu",
    # On Windows they may start themselves again, and the pipe would be lost.
    "--do-not-de-elevate", "--edge-skip-compat-layer-relaunch",
    # Nothing of its own: no extensions, accounts, saved passwords, updates or reports.
    "--disable-extensions", "--disable-component-extensions-with-background-pages", "--disable-background-networking", "--disable-component-update",
    "--disable-sync", "--disable-breakpad", "--disable-crash-reporter", "--disable-domain-reliability", "--no-pings", "--password-store=basic", "--use-mock-keychain",
    "--deny-permission-prompts",
    # No network: it resolves no name, and what it tries on its own goes to a proxy that does not exist.
    "--host-resolver-rules=MAP * ~NOTFOUND", "--proxy-server=http://none.invalid:1", "--proxy-bypass-list=<-loopback>", "--disable-quic",
    "--webrtc-ip-handling-policy=disable_non_proxied_udp",
    # The first two made it speak to the local network by itself. The other, to ask for files as if they were the page.
    "--disable-features=WebRtcHideLocalIpsWithMdns,MediaRouter,InterestGroupStorage",
    "--disable-remote-fonts", "--js-flags=--max-old-space-size=512"]

# A page can have Chrome open another program, as the one for mail with a message already written, but only one until somebody touches the window, and here
# nobody does. So that one is spent before any page comes, on a program that does not exist.
NOBODY = "miga-nobody:nothing"

ENVIRONMENT = ("PATH", "LANG", "TZ", "TMPDIR", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
# Chrome expects the pipe in these two descriptors, and Python cannot choose the number of those it hands over.
LAUNCH = ("import os, sys, resource as r\n"
          "a, b, memory = map(int, sys.argv[1:4])\n"
          "if sys.platform == 'linux': r.setrlimit(r.RLIMIT_DATA, (memory, memory))\n"        # macOS counts what is reserved too, and it would not open
          "os.dup2(a, 3); os.dup2(b, 4); os.execv(sys.argv[4], sys.argv[4:])")

# How it is, how much text it shows, and whether that text says that there is more to come.
STATE = r"""(() => {
    const text = document.body ? document.body.innerText.trim() : ""
    return [document.readyState, text.length, /(^|[\n\t])(loading|please wait|cargando|chargement|загрузка|加载中|読み込み中)[\s.…]*([\n\t]|$)/i.test(text)]
})()"""
# What it shows and where it is: without what is hidden, which only a browser knows, and with what its components keep to themselves (their shadow roots).
# In a form, `e.remove` can be a field with that name.
HTML = f"""(() => {{
    const its = Element.prototype, shadow = Object.getOwnPropertyDescriptor(its, "shadowRoot").get
    const roots = [], hidden = [], see = where => where.querySelectorAll("*").forEach(e => {{
        const root = shadow.call(e)
        if (!(e instanceof HTMLScriptElement) && getComputedStyle(e).display == "none") hidden.push(e)
        else if (root) roots.push(root), see(root)
    }})
    see(document.body)
    hidden.forEach(e => its.remove.call(e))         // afterwards: each one makes the next style be worked out again
    return ["<!DOCTYPE html><html>" + document.documentElement.getHTML({{shadowRoots: roots}}).replace(/<style[^]*?<[/]style>/g, "").slice(0, {MAX_HTML}), location.href]
}})()"""


class Trouble(Exception):
    """The browser could not bring the page; the message says why, and goes to the agent as is: never with words of the site."""


class Allowance:
    """What a page may still download, all its files together."""

    def __init__(self):
        self.left = MAX_BYTES

    def spend(self, size):
        self.left -= size
        if self.left < 0:
            raise Trouble("the page downloads too much")


def installed(setting="1"):
    """The browser to use: the one the setting names, or the first one found. Raises Trouble with what to do about it."""
    if setting != "1":
        if found := shutil.which(setting):
            return found
        raise Trouble(f"MIGA_BROWSER says {setting}, and there is no such program")
    if sys.platform == "win32":
        places = [Path(os.environ[v]) for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA") if v in os.environ]
    else:
        places = [Path("/Applications"), Path.home() / "Applications"] if sys.platform == "darwin" else [None]
    for name in PROGRAMS.get(sys.platform, PROGRAMS["linux"]):
        for place in places:
            if found := shutil.which(place / name if place else name):
                return found
    raise Trouble("no Chrome, Edge or Brave was found on this machine; MIGA_BROWSER can name another program of the same family")


class Chrome:
    """A running browser and the pipe to it. `on_event` receives what it tells without being asked."""

    def __init__(self, program, on_event, loop, errors=subprocess.DEVNULL):
        self.waiting, self.last, self.on_event, self.loop, self.commands = {}, 0, on_event, loop, queue.SimpleQueue()
        self.said, self.gone = 0, ""        # what it has told of this page; why it cannot be used any more
        for old in Path(tempfile.gettempdir()).glob("miga-browser-*"):       # of a Miga that died before it could delete it
            with contextlib.suppress(OSError):
                if time.time() - old.stat().st_mtime > 86400:
                    shutil.rmtree(old, ignore_errors=True)
        self.profile = tempfile.mkdtemp(prefix="miga-browser-")
        its_in, out = os.pipe()
        self.inp, its_out = os.pipe()
        flags = [*FLAGS, f"--user-data-dir={self.profile}"]
        # With its home in the profile too: it left files in the user's, and there is no reason for it to know what is in our environment.
        env = {k: v for k, v in os.environ.items() if k.upper() in ENVIRONMENT} | {"HOME": self.profile}
        if sys.platform == "linux":         # its temporary files too; on macOS the path of a socket in there could be too long
            env["TMPDIR"] = self.profile
        quiet = {"env": env, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": errors}
        try:
            if sys.platform == "win32":
                import msvcrt
                handles = [msvcrt.get_osfhandle(x) for x in (its_in, its_out)]
                for h in handles:
                    os.set_handle_inheritable(h, True)
                self.process = subprocess.Popen([program, *flags, "--remote-debugging-io-pipes={},{}".format(*handles)], **quiet,
                                                startupinfo=subprocess.STARTUPINFO(lpAttributeList={"handle_list": handles}))
            else:
                self.process = subprocess.Popen([sys.executable, "-ISc", LAUNCH, str(its_in), str(its_out), str(MEMORY), program, *flags], **quiet,
                                                pass_fds=(its_in, its_out), start_new_session=True)
        finally:
            os.close(its_in)
            os.close(its_out)
        # Both ends in threads: writing also waits, when the browser does not read, and the rest of Miga must not wait with it.
        threading.Thread(target=self._listen, name="browser", daemon=True).start()
        threading.Thread(target=self._write, args=(open(out, "wb", 0),), name="browser", daemon=True).start()

    def _write(self, out):
        with contextlib.suppress(OSError), out:         # when the browser is gone, _listen tells
            for command in iter(self.commands.get, None):
                while command:
                    command = command[out.write(command):]

    def _listen(self):
        buffer, why = bytearray(), "the browser closed"
        while True:
            try:
                data = os.read(self.inp, 1 << 16)
            except OSError:
                data = b""
            if not data:
                break
            buffer += data
            self.said += len(data)
            if len(buffer) > MAX_SAID or self.said > MAX_SAID_PAGE:
                why = "the page sends too much"
                break           # without its pipe, it closes
            if b"\0" in data:
                *messages, buffer = buffer.split(b"\0")
                for m in messages:
                    self.loop.call_soon_threadsafe(self._receive, json.loads(m))
        os.close(self.inp)
        with contextlib.suppress(RuntimeError):         # the loop may be closed by now
            self.loop.call_soon_threadsafe(self.lost, why)

    def _receive(self, m):
        if (answer := self.waiting.pop(m.get("id"), None)) and not answer.done():
            if "error" in m:
                answer.set_exception(Trouble(m["error"].get("message", "error")))
            else:
                answer.set_result(m["result"])
        elif "method" in m:
            self.on_event(m)

    def lost(self, why):
        self.gone = self.gone or why
        for answer in self.waiting.values():
            if not answer.done():
                answer.set_exception(Trouble(self.gone))
        self.waiting.clear()

    def tell(self, method, session=None, **params):
        """Sends a command. What it returns can be awaited, or not."""
        self.last += 1
        answer = self.loop.create_future()
        answer.add_done_callback(lambda a: a.cancelled() or a.exception())      # nobody has to look
        if self.gone:           # it went between one question and the next: nobody would answer this one, and the page would wait for all its time
            answer.set_exception(Trouble(self.gone))
            return answer
        self.waiting[self.last] = answer
        self.commands.put(json.dumps({"id": self.last, "method": method, "params": params} | ({"sessionId": session} if session else {})).encode() + b"\0")
        return answer

    def close(self):
        """There is nothing in it to save: it is killed with the processes it started, which could write their last files after it. Then its profile goes."""
        self.commands.put(None)
        if self.process.poll() is None:
            if sys.platform == "win32":
                self.process.kill()
            else:
                os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait()
        for _ in range(30):         # some file may still be in use for a moment
            shutil.rmtree(self.profile, ignore_errors=True)
            if not os.path.exists(self.profile):
                break
            time.sleep(0.1)


class Browser:
    """Opens a browser when a page needs it, one page at a time, and closes it when it is no longer used.

    `network` is a context manager for each page. It gives what the browser uses instead of a network:
    `await ask(method, url, headers, body, allowance)` -> (status, [(name, value)], body). It spends the allowance as it downloads.
    Only what it says with a Trouble is told to the agent."""

    def __init__(self, network, setting="1", rest=REST_S, errors=subprocess.DEVNULL):
        self.network, self.setting, self.rest, self.errors = network, setting, rest, errors
        self.turn, self.chrome, self.page, self.alarm = asyncio.Lock(), None, None, None

    async def draw(self, url):
        """(the HTML of a page once its JavaScript has run, its final address). Raises Trouble."""
        if urlsplit(url).scheme not in ("http", "https"):
            raise Trouble("only http and https addresses can be opened")
        try:
            async with asyncio.timeout(TURN_S):
                await self.turn.acquire()
        except TimeoutError:
            raise Trouble("it was busy with other pages, which it draws one by one; ask again") from None
        try:
            if self.alarm:
                self.alarm.cancel()
            try:
                if self.chrome and self.chrome.gone:
                    await self._stop()
                if not self.chrome:
                    await self._start()
                async with asyncio.timeout(PAGE_S), self.network() as ask:
                    return await self._draw(url, ask)
            except TimeoutError:
                await self._stop()          # a page that keeps its process busy would also hold up the next one
                raise Trouble(f"it was not ready after {PAGE_S:.0f} s in the browser") from None
            except BaseException:
                if self.chrome and (self.chrome.gone or self.chrome.process.poll() is not None):
                    await self._stop()
                raise
            finally:
                self.alarm = asyncio.get_running_loop().call_later(self.rest, lambda: asyncio.ensure_future(self.close()))
        finally:
            self.turn.release()

    async def _start(self):
        program = installed(self.setting)
        self.chrome = await asyncio.to_thread(Chrome, program, self._event, asyncio.get_running_loop(), self.errors)
        tell = self.chrome.tell
        try:
            async with asyncio.timeout(START_S):
                self.agent = (await tell("Browser.getVersion"))["userAgent"]
                target = (await tell("Target.createTarget", url="about:blank"))["targetId"]
                await tell("Page.navigate", (await tell("Target.attachToTarget", targetId=target, flatten=True))["sessionId"], url=NOBODY)
                await tell("Target.closeTarget", targetId=target)
        except BaseException as e:
            await self._stop()
            if not isinstance(e, (Trouble, TimeoutError)):
                raise
            raise Trouble(f"{program} could not be used; MIGA_BROWSER can name another one, not from Snap or Flatpak") from None

    async def _stop(self):
        if chrome := self.chrome:
            self.chrome = None
            await asyncio.to_thread(chrome.close)

    async def close(self):
        async with self.turn:
            await self._stop()

    async def _draw(self, url, ask):
        tell, page = self.chrome.tell, {"ask": ask, "allowance": Allowance(), "files": MAX_FILES, "slots": asyncio.Semaphore(AT_ONCE), "refused": None, "jobs": set(), "end": time.monotonic() + ENOUGH_S}
        context = (await tell("Target.createBrowserContext"))["browserContextId"]
        try:
            page["frame"] = target = (await tell("Target.createTarget", url="about:blank", browserContextId=context))["targetId"]
            page["session"] = session = (await tell("Target.attachToTarget", targetId=target, flatten=True))["sessionId"]
            self.page, self.chrome.said = page, 0
            tell("Browser.setDownloadBehavior", behavior="deny", browserContextId=context)
            await tell("Emulation.setUserAgentOverride", session, userAgent=f"{self.agent} {USER_AGENT}", acceptLanguage="en,es")
            tell("Page.enable", session)            # to be told of its dialogs, which would stop everything
            await tell("Fetch.enable", session, patterns=[{"urlPattern": "*"}])
            gone = await tell("Page.navigate", session, url=url)
            if page["refused"] or gone.get("errorText"):
                raise Trouble(page["refused"] or f"the browser could not open it: {gone['errorText']}")
            return await self._finished(session, target)
        finally:
            self.page = None
            for job in page["jobs"]:
                job.cancel()
            tell("Target.disposeBrowserContext", browserContextId=context)

    async def _finished(self, session, frame):
        """Waits until the text stops growing, and takes the page."""
        changed, size = time.monotonic(), 0
        while True:
            state, length, more = await self._ask(session, frame, STATE) or ("loading", 0, True)
            now = time.monotonic()
            if length != size:
                size, changed = length, now
            if self.page["refused"]:
                raise Trouble(self.page["refused"])
            still = now - changed
            finished = state != "loading" and not more and (size >= LITTLE and still >= QUIET_S and not self.page["jobs"] or size >= ENOUGH and still >= STILL_S)
            if (finished or now > self.page["end"]) and (got := await self._ask(session, frame, HTML)):
                return got
            await asyncio.sleep(POLL_S)

    async def _ask(self, session, frame, question):
        """Evaluated in a world of our own, where the page has not been able to change what anything does. None while it goes from one page to another."""
        world = await self.chrome.tell("Page.createIsolatedWorld", session, frameId=frame, worldName="miga")
        try:
            got = await self.chrome.tell("Runtime.evaluate", session, expression=question, contextId=world["executionContextId"], returnByValue=True)
        except Trouble as e:
            if "context" not in str(e):
                raise
            return None
        return got["result"].get("value")

    def _event(self, m):
        page, session = self.page, m.get("sessionId")
        if not page or session != page["session"]:
            return
        if m["method"] == "Page.javascriptDialogOpening":
            self.chrome.tell("Page.handleJavaScriptDialog", session, accept=False)
        elif m["method"] == "Inspector.targetCrashed":
            self.chrome.lost("the page broke the browser, or needed too much memory")
        elif m["method"] == "Fetch.requestPaused" and not page["files"]:
            page["refused"] = "the page asks for too many files"
        elif m["method"] == "Fetch.requestPaused":
            page["files"] -= 1
            job = asyncio.create_task(self._bring(page, m["params"]))
            page["jobs"].add(job)
            job.add_done_callback(page["jobs"].discard)

    async def _bring(self, page, p):
        """Downloads for the browser what the page asks for."""
        tell, ask, q = self.chrome.tell, page["ask"], p["request"]
        itself = p["resourceType"] == "Document" and p["frameId"] == page["frame"]
        why = "BlockedByClient"
        try:
            if itself or (p["resourceType"] not in (*SKIP, "Document") and not STRANGERS.match(q["url"])):
                why = "Failed"
                body = b"".join(base64.b64decode(e.get("bytes", "")) for e in q.get("postDataEntries", ()))
                async with contextlib.nullcontext() if itself else page["slots"]:
                    page["allowance"].spend(0)
                    status, headers, body = await ask(q["method"], q["url"] + q.get("urlFragment", ""), q["headers"], body, page["allowance"])
                    if itself and not 200 <= status < 400:
                        raise Trouble(f"HTTP {status} from origin, also to a browser")
                    body = await asyncio.to_thread(lambda: base64.b64encode(body).decode())
                    return await tell("Fetch.fulfillRequest", page["session"], requestId=p["requestId"], responseCode=status,
                                      responseHeaders=[{"name": k, "value": v} for k, v in headers], body=body)
        except Exception as e:          # whatever happens to a file is the page's problem
            if itself:
                page["refused"] = str(e) if isinstance(e, Trouble) else type(e).__name__
        tell("Fetch.failRequest", page["session"], requestId=p["requestId"], errorReason=why)


# ── The switch: `miga browser` ──
TRIAL = "Drawn by the browser of this computer. " * 40


async def trial(setting):
    """Draws a page of our own, without network. Raises Trouble when the browser cannot be used."""
    @contextlib.asynccontextmanager
    async def network():
        async def ask(*_):
            return 200, [("content-type", "text/html")], f"<div id=x></div><script>x.textContent = '{TRIAL}'</script>".encode()
        yield ask
    with tempfile.TemporaryFile() as errors:
        browser = Browser(network, setting, errors=errors)
        try:
            page, _ = await browser.draw("https://trial.invalid/")
            if page.count(TRIAL.strip()) < 2:           # once in its code, and once drawn
                raise Trouble("it opened, but it did not draw a page")
        except Trouble as e:
            errors.seek(0)
            said = [line for line in errors.read().decode(errors="replace").splitlines() if line.strip() and "WARNING" not in line]
            raise Trouble(f"{e}. What it says: {said[-1].strip()[:300].rstrip('.')}" if said else str(e)) from None
        finally:
            await browser.close()


def old(program):
    """What to say of a browser that nobody updates: pages run their code in it, and its known holes are what a bad one would use."""
    updated = os.path.getmtime(os.path.realpath(program))
    if time.time() - updated > OLD_DAYS * 86400:
        return (f"\n! That browser is from {time.strftime('%Y-%m-%d', time.gmtime(updated))}. The pages that it draws run their code in it, so it should be up to date: "
                "update it before using it for this.")
    return ""


def switch(*args):
    """Turns it on or off for the service of this computer, or says how it is."""
    from . import background, home
    try:
        match args:
            case ():
                setting = home.written().get("MIGA_BROWSER") or "0"
                if setting == "0":
                    return print(f"Off: the pages that need JavaScript are not read. To draw them with the Chrome, Edge or Brave of this computer: {home.typed()} browser on")
                program = installed(setting)
                return print(f"On, with {program}. To turn it off: {home.typed()} browser off{old(program)}")
            case ("off",):
                setting = "0"
            case ("on",) | ("on", _):
                setting = "1" if len(args) == 1 else os.path.abspath(shutil.which(args[1]) or args[1])      # the service starts in another folder
                program = installed(setting)
                asyncio.run(trial(setting))
            case _:
                raise background.Problem(f"what can be said is: {home.typed()} browser [on | on PROGRAM | off]")
    except Trouble as e:
        raise background.Problem(f"{e}. Nothing was changed") from None
    home.change("MIGA_BROWSER", setting)
    if background.pid():
        background.stop()
        background.start()
    print("✓ Off. The pages that need JavaScript are not read." if setting == "0" else
          f"✓ On, with {program}. It is only opened for the pages that need JavaScript when they are read, not in searches, and closes after {REST_S} seconds. "
          f"To turn it off: {home.typed()} browser off{old(program)}")
