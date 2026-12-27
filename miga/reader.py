"""Reads pages: download, clean text, and the passages that answer a query.

URLs come from a model or from other people's pages, so every connection goes through `PublicNetwork`:
public addresses only, redirects included. Extraction runs in separate processes with time and memory limits.
"""
import asyncio
import contextlib
import functools
import ipaddress
import math
import os
import re
import socket
import time
import weakref
import zlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.cookiejar import DefaultCookiePolicy
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpcore
import httpx
from h2.exceptions import H2Error

from . import papers, social
from .browser import LITTLE, MAX_HTML as MAX_DRAWN, Browser, Trouble
from .doubt import DECLARED, FRAMED, MENUS, SHELL
from .passages import best, cost, gist, repeats
from .process import NotParsed, extract
from .workers import MOST, Workers

# It says what it is. CONTACT (a URL or email) is optional; Wikimedia asks automated clients for one.
CONTACT = os.environ.get("CONTACT", "").strip()
USER_AGENT = f"agent-page-reader/0.1 (self-hosted{'; ' + CONTACT if CONTACT else ''})"
# ARCHIVE=1 looks up blocked or missing pages in the Internet Archive. Off unless asked for: it tells a third party what is being read.
ARCHIVE = os.environ.get("ARCHIVE", "0") == "1"

# MIGA_BROWSER=1 opens with the Chrome, Edge or Brave of this machine the pages that are empty without JavaScript; instead of 1, the path of another one.
BROWSER = os.environ.get("MIGA_BROWSER", "0").strip() or "0"
UNDRAWN = (MENUS, DECLARED, SHELL)      # what a page is said to be when only a browser would get more of it
ABSENT = tuple(re.split("[.,]", said)[0] for said in (MENUS, DECLARED))         # those whose text is not there at all, also after trying with a browser
MAX_ADDRESS = 4000
LITTLE_TEXT = "Little text arrived, so this may not be the whole page."
APP_FILES = 5               # with a browser at hand, a page with this many scripts and little text is drawn too, though nothing else gives it away

# Reddit's robots.txt excludes programs, so nothing is requested from it. REDDIT=1 is for the day that changes, and even then
# its robots.txt is asked first, and one refusal switches it off again.
REDDIT = os.environ.get("REDDIT", "0") == "1"
REDDIT_OFF = ("Reddit is switched off in this reader, because its robots.txt excludes programs; nothing was requested. "
              "Web search results still carry snippets of its posts")
REDDIT_ROBOTS, ROBOTS_TTL_S = f"https://{social.REDDIT_HOST}/robots.txt", 24 * 3600

DOWNLOAD_S, EXTRACT_S = 10.0, 10.0
MAX_HTML, MAX_PDF = 3_000_000, 25_000_000
PER_SITE = 2
ARCHIVED_TTL_S = 3600
READER = 7                  # raise it when pages are read differently, so that those kept by an older version are read again
SPARE = 3                   # a search downloads one page ahead for every 3 it wants: the slowest one no longer decides how long it takes
# How much longer a search waits for the rest once it has 1, 2, 3... pages: this many times what those took, and at least these seconds. The first ones
# bring nearly everything: in 160 recorded searches the snippets had 59 answers; with one page there were 69, with two 74, and with all of them 76.
PATIENCE = (1, .6), (1, .5), (.5, .25), (.25, .1), (0, .1)
# With this many pages in, it also stops when nothing arrives for QUIET_S and none of the rest has begun to: a page takes most of its time to begin, and once it
# has, it is nearly here.
BEGUN, QUIET_S = 2, .05
SEARCH_CHARS = 6000         # passages added to one search, all pages together, at most
SEARCH_WEAK = 0.55          # the second half of it is only for those that score this share of the best one: a question with a clear answer gets a short one
PAGE_CHARS, QUERY_CHARS = 12_000, 8000      # one read, from the top or only what matches a query

# Pages with no text worth reading. They stay in the results; a search just does not spend a read on them.
NO_TEXT = re.compile(r"(^|\.)(youtube\.com|youtu\.be|tiktok\.com|instagram\.com|facebook\.com|x\.com|twitter\.com|pinterest\.[a-z.]+|"
                     r"vimeo\.com|dailymotion\.com|spotify\.com|soundcloud\.com)$")
# A site that turned a program away does it again: of 119 visits after a refusal, 118 were refused; after a page that needs JavaScript, 16 of 21. So searches
# leave it alone for this long, and four times as long if it is still so afterwards. Asking for one of its pages is always possible.
SKIP_S = 6 * 3600
REFUSES = re.compile(r"^HTTP (401|402|403|429) |\(bot challenge\)|a bot check|a login form")
NEEDS_JS = re.compile(r"JavaScript")
PATIENCE_S = 20             # how long a read waits for its turn on a site that only takes slow visitors
REFUSED_S = 6 * 3600        # rest after such a site blocks us; asking again soon would only confirm that we are a program


class Failure(Exception):
    """The page could not be read; the message goes to the agent as is."""

    def __init__(self, message, archivable=False):
        super().__init__(message)
        self.archivable = archivable


class NotAllowed(Failure):
    """Invalid URL, or one that points into a private network."""


# ── Network ───────────────────────────────────────────────────────────────────

# Neither is of this network, and both are of whoever lends the computer or the house: what serves the machines of Azure from inside, and private addresses of before 2004.
INSIDE = (ipaddress.ip_network("168.63.129.16/32"), ipaddress.ip_network("fec0::/10"))
# Ports of other services, which a page could speak to through us. Browsers refuse the same ones: fetch.spec.whatwg.org/#bad-port
NOT_WEB = {0, 1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79, 87, 95, 101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119, 123, 135, 137, 139,
           143, 161, 179, 389, 427, 465, 512, 513, 514, 515, 526, 530, 531, 532, 540, 548, 554, 556, 563, 587, 601, 636, 989, 990, 993, 995, 1719, 1720, 1723, 2049, 3659, 4045,
           4190, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080}
# Asking for the address of a name can hold a thread for half a minute. In threads of their own, those of a page cannot stop the rest of Miga.
NAMES, NAMES_DRAWN = (ThreadPoolExecutor(n, thread_name_prefix="names") for n in (16, 4))
NAT64 = ipaddress.ip_network("64:ff9b::/96")
IPV4_COMPATIBLE = ipaddress.ip_network("::/96")


class Refused(Failure):
    """The site does not want us now."""

    def __init__(self, message, status, wait=0):
        super().__init__(message, archivable=True)
        self.status, self.wait = status, wait       # wait: seconds, when it says so


def is_public(address):
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:
        if ip in IPV4_COMPATIBLE:
            return False
        # IPv6 forms that carry an IPv4 address: the inner one decides.
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo and ip.teredo[1])
        if ip in NAT64:
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner:
            return is_public(str(inner))
    return ip.is_global and not ip.is_multicast and not any(ip in network for network in INSIDE)


async def resolve(host, port, threads=NAMES):
    try:
        info = await asyncio.get_running_loop().run_in_executor(threads, functools.partial(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM))
    except OSError:
        raise Failure(f"cannot resolve host {host}") from None
    return sorted({i[4][0] for i in info}, key=lambda a: ":" in a)     # IPv4 first


class PublicNetwork(httpcore.AsyncNetworkBackend):
    """Resolves, checks, and connects to the SAME address it checked, which leaves no gap for DNS rebinding."""

    def __init__(self, resolve=resolve):
        self.base, self.resolve = httpcore.AnyIOBackend(), resolve

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        if port in NOT_WEB:
            raise NotAllowed(f"port {port} is not for web pages")
        addresses = await self.resolve(host, port)
        if not addresses or not all(is_public(a) for a in addresses):
            raise NotAllowed(f"{host} is not a public address")
        for i, a in enumerate(addresses[:3], 1):
            try:
                return await self.base.connect_tcp(a, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout):
                if i == len(addresses[:3]):
                    raise

    async def connect_unix_socket(self, *a, **k):
        raise NotAllowed("unix sockets are not allowed")

    async def sleep(self, seconds):
        await self.base.sleep(seconds)


class Remembered:
    """The addresses of each name, for as long as a page is open: its own name cannot be of the site first, and of something in this house later."""

    def __init__(self):
        self.known = {}

    async def __call__(self, host, port):
        if host not in self.known:
            self.known[host] = asyncio.ensure_future(resolve(host, port, NAMES_DRAWN))
        return await asyncio.shield(self.known[host])


def client(names=resolve):
    # HTTP/2 matters: Wikimedia answers 403 to this same client over HTTP/1.1.
    # Whoever reads a page of a site often wants another a few seconds later: over the same connection it takes a third less.
    t = httpx.AsyncHTTPTransport(http2=True, limits=httpx.Limits(max_connections=40, max_keepalive_connections=10, keepalive_expiry=60))
    t._pool._network_backend = PublicNetwork(names)     # httpx does not expose it; test_reader checks it still takes effect
    return httpx.AsyncClient(
        transport=t, timeout=httpx.Timeout(DOWNLOAD_S, connect=5), follow_redirects=True, max_redirects=6, trust_env=False,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8",
                 "Accept-Language": "en,es;q=0.8,*;q=0.5", "Accept-Encoding": "gzip, deflate"})


def normalize(url):
    url = (url or "").strip()
    if "://" not in url:
        url = "https://" + url
    try:
        u = urlsplit(url)
        u.port
    except ValueError:
        raise NotAllowed("invalid URL") from None
    if u.scheme not in ("http", "https") or not u.hostname:
        raise NotAllowed("only http and https URLs can be read")
    if u.username or u.password:
        raise NotAllowed("URLs with credentials are not allowed")
    # GitHub's file view is mostly interface; the raw file is what one wants to read.
    if m := re.fullmatch(r"/([^/]+/[^/]+)/blob/(.+)", u.path) if u.hostname == "github.com" else None:
        return f"https://raw.githubusercontent.com/{m[1]}/{m[2]}"
    # In some pages drawn by JavaScript, what follows # says which one it is.
    return u._replace(fragment=u.fragment if u.fragment.startswith(("/", "!")) else "").geturl()


def decoder(encoding):
    """An incremental decompressor whose output can be capped, or None. httpx's own expands a whole chunk before anyone can look."""
    if encoding in ("", "identity"):
        return None
    if encoding in ("gzip", "x-gzip"):
        return zlib.decompressobj(31)
    if encoding == "deflate":
        return zlib.decompressobj()
    raise Failure(f"unsupported content encoding {encoding[:40]!r}")


# ── Turns ─────────────────────────────────────────────────────────────────────

class Turns:
    """Spaces out the requests to a site that blocks whoever goes faster. Kept in the cache, so a restart does not forget."""

    def __init__(self, cache, clock=time.time):
        self.cache, self.clock, self.free = cache, clock, {}

    def wait(self, source):
        if source.name not in self.free:
            self.free.setdefault(source.name, (self.cache.get(f"turn:{source.name}") or {}).get("free", 0))     # `rest` may have been first
        return max(0.0, self.free[source.name] - self.clock())

    def rest(self, source, seconds):
        self.free[source.name] = max(self.free.get(source.name, 0), self.clock() + seconds)
        self.cache.put(f"turn:{source.name}", {"free": self.free[source.name]}, seconds)

    async def take(self, source, patience):
        wait = self.wait(source)
        if wait > patience:
            raise Failure(f"{source.name} is not being asked right now, to avoid a block or because of one (at most one request every "
                          f"{source.pace:.0f} s). Next turn in {math.ceil(wait)} s: try again then, or use another source")
        self.rest(source, wait + source.pace)       # taken before waiting, so that two readers cannot get the same one
        await asyncio.sleep(wait)


# ── Reader ────────────────────────────────────────────────────────────────────

def caveats(d):
    """What whoever gets this page has to know to not take it for more than it is."""
    notes = [f"Archived copy from {d['archived']}; the live page failed: {d['live_error']}"] if d.get("archived") else []
    if d.get("doubt"):
        notes.append(d["doubt"])
    if d["truncated"]:
        notes.append("The document is larger than the reader's limit; its end is missing.")
    return notes


def absent(d):
    """Whether what arrived is not what the page says: its menus, or what it declares about itself."""
    return (d.get("doubt") or "").startswith(ABSENT)


def in_content(d):
    """Puts in the `content` of each result what its page says and what to know about it: many programs read nothing else."""
    for i, r in enumerate(d["results"]):
        r["content"] = "\n".join(filter(None, [i == 0 and d.get("note") and f"[{d['note']}]", not r.pop("repeated", False) and r.get("content"),
                                               "\n[...]\n".join(r.pop("passages", ())), r.get("note") and f"[{r.pop('note')}]"]))
    return d


class Reader:
    def __init__(self, cache, http=None, archive=ARCHIVE, workers=None, reddit=REDDIT, browser=BROWSER):
        self.cache, self.http, self.archive, self.reddit = cache, http or client(), archive, reddit
        self.reddit_off = REDDIT_OFF
        self.http.event_hooks = {"request": [self._keep_out_of_reddit]}     # runs before every request, redirects included
        self.workers = Workers(workers or min(MOST, os.cpu_count() or 1))
        self.sites = weakref.WeakValueDictionary()
        self.turns = Turns(cache)
        self.browser = Browser(self._network, browser) if browser != "0" else None
        self.closed = {}                # host -> [how sure we are that it turns us away, from 0 to 4; until when searches skip it]
        self.counts = Counter()
        self.answering = weakref.WeakSet()      # the tasks whose page has begun to arrive

    async def close(self):
        if self.browser:
            await self.browser.close()
        await self.http.aclose()
        self.workers.close()
        self.cache.close()

    async def _keep_out_of_reddit(self, request):
        host = request.url.raw_host.decode("ascii", "replace")
        if social.is_reddit(host):
            if not self.reddit:
                raise Failure(self.reddit_off)
            if host != social.REDDIT_HOST:
                raise Failure("This address leads to Reddit, where only the full address of a post or community can be read")

    async def page(self, url, archive=True, fresh=False, patience=PATIENCE_S, draw=True):
        """The whole page: {url, final_url, title, content, type, via, fetched_at, truncated, doubt}. Raises Failure."""
        url = normalize(url)
        if not self.reddit and social.is_reddit(urlsplit(url).hostname):
            raise Failure(self.reddit_off)
        try:
            special = social.route(url)
        except ValueError as e:
            raise Failure(str(e)) from None
        url = special.url if special else url
        draw = draw and self.browser and not special
        if not fresh and (d := await asyncio.to_thread(self.cache.get, url)) and d.pop("reader", 0) == READER and (
                archive or not d.get("archived")) and not (d.pop("bare") and draw):
            return d | {"via": "cache"}
        try:
            d = await (self._post(special, patience) if special else self._drawn(url) if draw else self._document(url))
            if not special:
                # A page that had to be drawn is one that searches, which do not draw, cannot read.
                await self._knocked(url, DECLARED if d["via"] == "browser" or (d["doubt"] or "").startswith(ABSENT[1]) else None)
        except Failure as e:
            self.counts["failed"] += 1
            if not special:
                await self._knocked(url, e)
            # A query string may carry a token, so those URLs are never sent to a third party.
            if not (archive and self.archive and e.archivable) or urlsplit(url).query:
                raise
            try:
                d = await self._attempt(f"https://web.archive.org/web/2id_/{url}")
            except Failure as e2:
                why = "no archived copy" if "404" in str(e2) else f"archived copy also failed: {e2}"
                raise Failure(f"{e} ({why})") from None
            date = re.search(r"/web/(\d{4})(\d\d)(\d\d)", d["final_url"])
            d |= {"via": "archive", "archived": "-".join(date.groups()) if date else "unknown date", "live_error": str(e), "bare": False}
        self.counts[d["via"]] += 1
        d["url"], bare = url, d.pop("bare")
        await asyncio.to_thread(self.cache.put, url, d | {"reader": READER, "bare": bare}, ARCHIVED_TTL_S if d.get("archived") else None)
        return d

    async def _post(self, special, patience):
        """A post on a site with its own reader."""
        source, address, url = special
        if source is social.REDDIT and not await self._reddit_lets_programs_in(address):
            raise Failure("Reddit is switched on in this reader, but its robots.txt still excludes programs "
                          "or could not be read, so the post was not requested")
        await self.turns.take(source, patience)
        try:
            d = await self._attempt(address, functools.partial(social.parse, source.name))
        except Refused as e:
            if source is social.REDDIT and not (e.status == 429 and e.wait):
                self.reddit, self.reddit_off = False, (f"Reddit refused this reader ({e}), so it is switched off until somebody restarts "
                                                       "the service. Web search results still carry snippets of its posts")
                raise Failure(self.reddit_off) from None
            wait = e.wait or REFUSED_S
            self.turns.rest(source, wait)
            raise Failure(f"{source.name} is blocking this reader ({e}). It will be left alone for "
                          f"{f'{wait / 3600:.0f} h' if wait > 5400 else f'{math.ceil(wait / 60)} min'}; "
                          "web search results still carry a snippet of its posts") from None
        return {**d, "url": url, "final_url": url}

    async def _reddit_lets_programs_in(self, address):
        """Only asked with REDDIT=1, and once a day. If the answer does not arrive, it is a no."""
        if not (known := await asyncio.to_thread(self.cache.get, "robots:Reddit")):
            rules = RobotFileParser()
            try:
                rules.parse((await self._download(REDDIT_ROBOTS))[0].decode("utf-8", "replace").splitlines())
                known = {"allowed": rules.can_fetch("*", address)}
            except (Failure, httpx.HTTPError):
                known = {"allowed": False}
            await asyncio.to_thread(self.cache.put, "robots:Reddit", known, ROBOTS_TTL_S)
        return known["allowed"]

    async def _document(self, url):
        """The address itself, except for a PDF of arXiv that has a complete web version, or one that is inside a page."""
        if web := papers.web_version(url):
            try:
                d = await self._attempt(web)
                if not (d["doubt"] or d["truncated"]):
                    return d
            except Refused:
                raise
            except Failure:
                pass
        d = await self._attempt(url)
        if (d["doubt"] or "").startswith(FRAMED) and urlsplit(url).path.lower().endswith(".pdf"):
            with contextlib.suppress(Failure):
                pdf = await self._attempt(d["doubt"].removeprefix(FRAMED))
                return pdf if pdf["type"] == "pdf" else d
        return d

    async def _drawn(self, url):
        """The document or, when what arrives needs JavaScript, the page as a browser draws it. When that does not help, what there was, and why."""
        d = None
        try:
            d = await self._document(url)
            if not d["bare"]:
                return d
        except Failure as e:
            if not NEEDS_JS.search(str(e)):
                raise
            empty = e
        try:
            page, final = await self.browser.draw(url)
            drawn = await self._understand(url, page.encode(errors="replace"), "text/html", final, len(page) >= MAX_DRAWN) | {"via": "browser", "bare": False}
            if not absent(drawn) and (not d or absent(d) or len(drawn["content"]) > len(d["content"])):
                if drawn["doubt"] == SHELL or not drawn["doubt"] and len(drawn["content"]) < LITTLE:
                    drawn["doubt"] = LITTLE_TEXT
                return drawn
            why = "the same"
        except (Trouble, Failure) as e:
            why = str(e).replace(" without running JavaScript", "")
        if not d:
            raise Failure(f"{empty}. In a browser: {why}")
        return d | {"bare": False, "doubt": f"{(d['doubt'] or LITTLE_TEXT).replace(', which is not run here', '')} In a browser: {why}."}

    async def _attempt(self, url, parse=None):
        try:
            return await self._try(url, parse)
        except H2Error:         # httpcore lets these through when a shared connection closes just as it opens
            try:
                return await self._try(url, parse)
            except H2Error as e:
                raise Failure(f"connection failed: {type(e).__name__}", archivable=True) from None

    async def _try(self, url, parse=None):
        site = self.sites.setdefault(urlsplit(url).hostname, asyncio.Semaphore(PER_SITE))
        async with site:
            try:
                with self.workers.expecting():
                    async with asyncio.timeout(DOWNLOAD_S):
                        body, kind, final, cut = await self._download(url)
            except TimeoutError:
                raise Failure(f"timed out after {DOWNLOAD_S:.0f} s", archivable=True) from None
            except httpx.TooManyRedirects:
                raise Failure("too many redirects") from None
            except (httpx.HTTPError, httpx.InvalidURL) as e:
                raise Failure(f"connection failed: {type(e).__name__}", archivable=True) from None
        return await self._understand(url, body, kind, final, cut, parse)

    async def _understand(self, url, body, kind, final, cut=False, parse=None):
        if len(final) > MAX_ADDRESS or not final.startswith(("http://", "https://")):      # a page can write there whatever it wants
            final = url
        d = await self._extract(parse, body) if parse else await self._extract(extract, body, kind, final, cut)
        if d["type"] == "html" and not d["doubt"]:
            d["doubt"] = papers.after_doi(url, body, d["text"], final)
        # `bare`: a browser may get more. Only for page().
        bare = d["doubt"] in UNDRAWN or not d["doubt"] and d["type"] == "html" and len(d["text"]) < LITTLE and body.count(b"<script") >= APP_FILES
        return {"url": url, "final_url": final, "title": d["title"], "content": d["text"], "type": d["type"], "via": "http",
                "fetched_at": int(time.time()), "truncated": d["truncated"] or bool(parse and cut), "doubt": d["doubt"], "bare": bare}

    async def _download(self, url):
        async with self.http.stream("GET", url) as r:
            if r.status_code != 200:
                # The status text comes from the site, so the standard phrase is used instead.
                phrase = HTTPStatus(r.status_code).phrase if r.status_code in HTTPStatus._value2member_map_ else "refused"
                challenge = " (bot challenge)" if r.headers.get("cf-mitigated") or r.status_code == 202 else ""
                message = f"HTTP {r.status_code} from origin: {phrase}{challenge}"
                if r.status_code in (401, 403, 429):
                    wait = r.headers.get("retry-after") or (r.status_code == 429 and r.headers.get("x-ratelimit-reset")) or ""
                    raise Refused(message, r.status_code, min(int(wait), 3600) if wait.isascii() and wait.isdigit() else 0)
                raise Failure(message, archivable=True)
            kind = re.sub(r"[^a-z0-9.+/-]", "", r.headers.get("content-type", "").split(";")[0].lower())[:80]
            if kind.split("/")[0] in ("image", "audio", "video", "font") or kind in ("application/zip", "application/gzip"):
                raise Failure(f"unsupported content type {kind}")
            self.answering.add(asyncio.current_task())
            limit, body = MAX_PDF if "pdf" in kind else MAX_HTML, bytearray()
            unzip = decoder(r.headers.get("content-encoding", "").strip().lower())
            try:
                async for chunk in r.aiter_raw():
                    body += unzip.decompress(chunk, limit + 1 - len(body)) if unzip else chunk
                    if len(body) > limit:
                        break
            except zlib.error:
                raise Failure("page is not valid compressed data") from None
            cut = len(body) > limit
            if cut and "pdf" in kind:
                raise Failure(f"PDF larger than {MAX_PDF // 1_000_000} MB")
            return bytes(body[:limit]), kind, str(r.url), cut       # the start of a huge HTML page is enough

    @contextlib.asynccontextmanager
    async def _network(self):
        """What the browser has instead of a network: every file a page asks for is downloaded with the same rules as the pages. The cookies are its own."""
        async with client(Remembered()) as http:
            http.event_hooks = self.http.event_hooks
            http.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))

            async def ask(method, url, headers, body, allowance):
                try:
                    return await get(method, url, headers, body, allowance)
                except Failure as e:
                    raise Trouble(str(e)) from None
                except (httpx.HTTPError, httpx.InvalidURL) as e:        # its message can have words of the site
                    raise Trouble(f"connection failed: {type(e).__name__}") from None

            async def get(method, url, headers, body, allowance):
                headers = {k: v for k, v in headers.items() if k.lower() not in ("user-agent", "accept-encoding")}
                async with http.stream(method, url, headers=headers, content=body, follow_redirects=False) as r:
                    data, unzip = bytearray(), decoder(r.headers.get("content-encoding", "").strip().lower())
                    async for chunk in r.aiter_raw():
                        data += (chunk := unzip.decompress(chunk, max(1, allowance.left + 1)) if unzip else chunk)
                        allowance.spend(len(chunk))
                    return r.status_code, [(k, v) for k, v in r.headers.multi_items() if k not in ("content-encoding", "content-length", "transfer-encoding")], bytes(data)
            yield ask

    async def _extract(self, fn, *args):
        try:
            return await self.workers.run(fn, *args, timeout=EXTRACT_S)
        except TimeoutError:
            raise Failure("page too complex to extract") from None
        except ValueError as e:
            raise Failure(str(e)[:200], archivable=True) from None
        except Exception as e:
            raise Failure(f"page could not be extracted: {e if isinstance(e, NotParsed) else type(e).__name__}") from None

    async def read(self, url, query="", max_chars=None, offset=0, fresh=False):
        """A window of the page or, given a `query`, its most relevant passages. Raises Failure."""
        d = await self.page(url, fresh=fresh)
        text = d.pop("content")
        d["total_chars"] = len(text)
        if query.strip():
            chosen, = await asyncio.to_thread(best, query, [(d["title"], text)], max_chars or QUERY_CHARS, start=True)
            if chosen:
                return {**d, "content": "\n\n[...]\n\n".join(chosen), "selection": "passages"}
        end = min(len(text), offset + (max_chars or PAGE_CHARS))
        return {**d, "content": text[offset:end], "selection": "window", "offset": offset,
                "next_offset": end if end < len(text) else None}

    async def add_passages(self, query, results, pages=6, budget=SEARCH_CHARS, deadline=5.0):
        """Reads `pages` of the first results and adds `passages` to them. A few more are downloaded ahead, in case one fails or is slow.
        Whatever does not arrive in time is left out."""
        t0 = time.monotonic()
        await asyncio.to_thread(self._recall, results[:pages + pages // SPARE])     # it seldom gets further down
        end = t0 + deadline
        queue, running, read, failed = self._readable(results), {}, [], 0

        def start():
            if r := next(queue, None):
                running[asyncio.create_task(self._page_or_none(r["url"]))] = r
        for _ in range(pages + pages // SPARE):
            start()
        while running and len(read) < pages and (left := end - time.monotonic()) > 0:
            enough = sum(d["via"] != "cache" for _, d in read) >= BEGUN
            done, _ = await asyncio.wait(running, timeout=min(left, QUIET_S) if enough else left, return_when=asyncio.FIRST_COMPLETED)
            if enough and not done and self.answering.isdisjoint(running):
                break
            for t in done:
                r = running.pop(t)
                if t.exception() is None and (d := t.result()) and not absent(d):
                    read.append((r, d))
                else:
                    failed += 1
                    if len(running) + len(read) < pages:
                        start()
            if read:
                now, (times, least) = time.monotonic(), PATIENCE[min(len(read), len(PATIENCE)) - 1]
                end = min(end, now + max(times * (now - t0), least))
        for t in running:
            t.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        read = read[:pages]
        failed += min(len(running), pages - len(read))

        def pick():
            pages = [(d["title"], d["content"]) for _, d in read]
            for (r, d), texts in zip(read, best(query, pages, budget, weak=SEARCH_WEAK, measure=cost)):
                if texts:
                    r["passages"] = texts
                    r["repeated"] = repeats(gist(r.get("content") or ""), gist("\n".join(texts)))      # the snippet adds nothing to them
                    if d.get("doubt"):
                        r["note"] = d["doubt"]
        await asyncio.to_thread(pick)
        return {"read": len(read), "failed": failed, "seconds": round(time.monotonic() - t0, 2)}

    def _recall(self, results):
        """What the cache knows of these sites, in a thread and before it is needed: a disk that takes its time would stop the whole service."""
        for r in results:
            self._door(urlsplit(r["url"]).hostname or "")
            with contextlib.suppress(ValueError):
                if special := social.route(r["url"]):
                    self.turns.wait(special.source)

    def _readable(self, results):
        """The results worth a read, in order. From a site that takes slow visitors, only one, and only if it is its turn."""
        used = set()
        for r in results:
            host = urlsplit(r["url"]).hostname or ""
            if NO_TEXT.search(host) or self._door(host)[1] > time.time():
                continue
            if not self.reddit and social.is_reddit(host):
                continue
            try:
                special = social.route(r["url"])
            except ValueError:
                continue
            if special:
                if special.source in used or self.turns.wait(special.source):
                    continue
                used.add(special.source)
            yield r

    async def _page_or_none(self, url):
        """For searches: no archive, no browser, and no waiting for a turn."""
        try:
            return await self.page(url, archive=False, patience=0, draw=False)
        except Failure:
            return None

    def _door(self, host):
        if not (known := self.closed.get(host)):
            if len(self.closed) > 5000:
                self.closed.clear()
            known = self.closed.setdefault(host, self.cache.get(f"door:{host}") or [0, 0])      # another thread may have been first
        return known

    async def _knocked(self, url, failure=None):
        """Remembers whether a site let us read. A timeout or a page that is gone say nothing: they may be our connection, or that page."""
        host, why = urlsplit(url).hostname or "", str(failure or "")
        if host not in self.closed:
            await asyncio.to_thread(self._door, host)
        sure, until = self._door(host)
        if not failure:
            now, rest = 0, 0
        elif until > time.time():
            return                  # known already
        elif REFUSES.search(why):
            now, rest = min(sure + 2, 4), getattr(failure, "wait", 0)
        elif NEEDS_JS.search(why):
            now, rest = min(sure + 1, 4), 0
        else:
            return
        if now or sure:
            rest = rest or (0 if now < 2 else SKIP_S if now < 4 else 4 * SKIP_S)
            self.closed[host] = [now, time.time() + rest]
            await asyncio.to_thread(self.cache.put, f"door:{host}", self.closed[host], rest + 7 * 24 * 3600)
