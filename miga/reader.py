"""Reads pages: download, clean text, and the passages that answer a query.

URLs come from a model or from other people's pages, so every connection goes through `PublicNetwork`:
public addresses only, redirects included. Extraction runs in separate processes with time and memory limits.
"""
import asyncio
import functools
import ipaddress
import math
import multiprocessing
import os
import re
import socket
import time
import weakref
import zlib
from collections import Counter
from concurrent.futures import BrokenExecutor, ProcessPoolExecutor
from http import HTTPStatus
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpcore
import httpx
from h2.exceptions import H2Error

from . import papers, social
from .extract import MENUS, extract, limit_memory
from .passages import select, split

# It says what it is. CONTACT (a URL or email) is optional; Wikimedia asks automated clients for one.
CONTACT = os.environ.get("CONTACT", "").strip()
USER_AGENT = f"agent-page-reader/0.1 (self-hosted{'; ' + CONTACT if CONTACT else ''})"
# ARCHIVE=1 looks up blocked or missing pages in the Internet Archive. Off unless asked for: it tells a third party what is being read.
ARCHIVE = os.environ.get("ARCHIVE", "0") == "1"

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
READER = 4                  # raise it when pages are read differently, so that those kept by an older version are read again
SPARE = 3                   # a search downloads one page ahead for every 3 it wants: the slowest one no longer decides how long it takes
ENOUGH, LAST_CALL_S = 2 / 3, 0.5    # once this share of the pages is in, the others get as long again as these took, and at least this long
SEARCH_CHARS = 6000        # passages added to one search, all pages together

# Pages with no text worth reading. They stay in the results; a search just does not spend a read on them.
NO_TEXT = re.compile(r"(^|\.)(youtube\.com|youtu\.be|tiktok\.com|instagram\.com|facebook\.com|x\.com|twitter\.com|pinterest\.[a-z.]+|"
                     r"vimeo\.com|dailymotion\.com|spotify\.com|soundcloud\.com)$")
SKIP_AFTER, SKIP_S = 2, 6 * 3600
PATIENCE_S = 20             # how long a read waits for its turn on a site that only takes slow visitors
REFUSED_S = 6 * 3600        # rest after such a site blocks us; asking again soon would only confirm that we are a program
REFUSES = re.compile(r"^HTTP (401|403|429) |without running JavaScript")


class Failure(Exception):
    """The page could not be read; the message goes to the agent as is."""

    def __init__(self, message, archivable=False):
        super().__init__(message)
        self.archivable = archivable


class NotAllowed(Failure):
    """Invalid URL, or one that points into a private network."""


# ── Network ───────────────────────────────────────────────────────────────────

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
    return ip.is_global and not ip.is_multicast


async def resolve(host, port):
    try:
        info = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise Failure(f"cannot resolve host {host}") from None
    return sorted({i[4][0] for i in info}, key=lambda a: ":" in a)     # IPv4 first


class PublicNetwork(httpcore.AsyncNetworkBackend):
    """Resolves, checks, and connects to the SAME address it checked, which leaves no gap for DNS rebinding."""

    def __init__(self, resolve=resolve):
        self.base, self.resolve = httpcore.AnyIOBackend(), resolve

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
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


def client():
    # HTTP/2 matters: Wikimedia answers 403 to this same client over HTTP/1.1.
    t = httpx.AsyncHTTPTransport(http2=True, limits=httpx.Limits(max_connections=40, max_keepalive_connections=10))
    t._pool._network_backend = PublicNetwork()     # httpx does not expose it; test_reader checks it still takes effect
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
    return u._replace(fragment="").geturl()


def decoder(encoding):
    """An incremental decompressor whose output can be capped, or None. httpx's own expands a whole chunk before anyone can look."""
    if encoding in ("", "identity"):
        return None
    if encoding in ("gzip", "x-gzip"):
        return zlib.decompressobj(31)
    if encoding == "deflate":
        return zlib.decompressobj()
    raise Failure(f"unsupported content encoding {encoding[:40]!r}")


# ── Workers ───────────────────────────────────────────────────────────────────

class Workers:
    """One single-process pool per slot. The clock starts when a page gets its slot, and a page that hangs, or that
    nobody is waiting for any more, takes down only its own process."""

    def __init__(self, n):
        self.pools, self.free = [None] * n, asyncio.Queue()
        for i in range(n):
            self.free.put_nowait(i)
        self.context = multiprocessing.get_context("forkserver")
        self.context.set_forkserver_preload(["miga.extract"])      # new processes start with the parsers loaded

    async def run(self, fn, *args, timeout):
        slot = await self.free.get()
        healthy = False
        try:
            if self.pools[slot] is None:
                # A huge document leaves its process bloated for good; replacing it gives the memory back.
                self.pools[slot] = ProcessPoolExecutor(1, self.context, limit_memory, max_tasks_per_child=40)
            call = asyncio.get_running_loop().run_in_executor(self.pools[slot], functools.partial(fn, *args))
            try:
                result = await asyncio.wait_for(call, timeout)
            except (TimeoutError, BrokenExecutor):
                raise
            except Exception:
                healthy = True          # the document is bad, not the process
                raise
            healthy = True
            return result
        finally:
            if not healthy and (pool := self.pools[slot]):
                answers = pool._result_queue        # gone once it is told to stop
                pool.terminate_workers()
                if answers:         # killed halfway through an answer, the thread that reads it would wait for the rest forever
                    answers._writer.close()
                self.pools[slot] = None
            self.free.put_nowait(slot)

    async def warm(self):
        """Starts every process ahead of time; otherwise the first search after a start would miss pages."""
        await asyncio.gather(*(self.run(abs, 0, timeout=60) for _ in self.pools), return_exceptions=True)

    def close(self):
        for p in filter(None, self.pools):
            p.shutdown(wait=False, cancel_futures=True)


class Turns:
    """Spaces out the requests to a site that blocks whoever goes faster. Kept in the cache, so a restart does not forget."""

    def __init__(self, cache, clock=time.time):
        self.cache, self.clock, self.free = cache, clock, {}

    def wait(self, source):
        if source.name not in self.free:
            self.free[source.name] = (self.cache.get(f"turn:{source.name}") or {}).get("free", 0)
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


def in_content(d):
    """Puts in the `content` of each result what its page says and what to know about it: many programs read nothing else."""
    for i, r in enumerate(d["results"]):
        r["content"] = "\n".join(filter(None, [i == 0 and d.get("note") and f"[{d['note']}]", not r.pop("repeated", False) and r.get("content"),
                                               *r.pop("passages", ()), r.get("note") and f"[{r.pop('note')}]"]))
    return d


class Reader:
    def __init__(self, cache, http=None, archive=ARCHIVE, workers=None, reddit=REDDIT):
        self.cache, self.http, self.archive, self.reddit = cache, http or client(), archive, reddit
        self.reddit_off = REDDIT_OFF
        self.http.event_hooks = {"request": [self._keep_out_of_reddit]}     # runs before every request, redirects included
        self.workers = Workers(workers or min(4, os.cpu_count() or 1))
        self.sites = weakref.WeakValueDictionary()
        self.turns = Turns(cache)
        self.unreadable = {}            # host -> [failures in a row, skip until]
        self.counts = Counter()

    async def close(self):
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

    async def page(self, url, archive=True, fresh=False, patience=PATIENCE_S):
        """The whole page: {url, final_url, title, content, type, via, fetched_at, truncated, doubt}. Raises Failure."""
        url = normalize(url)
        if not self.reddit and social.is_reddit(urlsplit(url).hostname):
            raise Failure(self.reddit_off)
        try:
            special = social.route(url)
        except ValueError as e:
            raise Failure(str(e)) from None
        url = special.url if special else url
        if not fresh and (d := await asyncio.to_thread(self.cache.get, url)) and d.pop("reader", 0) == READER and (
                archive or not d.get("archived")):
            return d | {"via": "cache"}
        try:
            d = await (self._post(special, patience) if special else self._document(url))
        except Failure as e:
            self.counts["failed"] += 1
            # A query string may carry a token, so those URLs are never sent to a third party.
            if not (archive and self.archive and e.archivable) or urlsplit(url).query:
                raise
            try:
                d = await self._attempt(f"https://web.archive.org/web/2id_/{url}")
            except Failure as e2:
                why = "no archived copy" if "404" in str(e2) else f"archived copy also failed: {e2}"
                raise Failure(f"{e} ({why})") from None
            date = re.search(r"/web/(\d{4})(\d\d)(\d\d)", d["final_url"])
            d |= {"via": "archive", "archived": "-".join(date.groups()) if date else "unknown date", "live_error": str(e)}
        self.counts[d["via"]] += 1
        d["url"] = url
        await asyncio.to_thread(self.cache.put, url, d | {"reader": READER}, ARCHIVED_TTL_S if d.get("archived") else None)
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
        if not (known := self.cache.get("robots:Reddit")):
            rules = RobotFileParser()
            try:
                rules.parse((await self._download(REDDIT_ROBOTS))[0].decode("utf-8", "replace").splitlines())
                known = {"allowed": rules.can_fetch("*", address)}
            except (Failure, httpx.HTTPError):
                known = {"allowed": False}
            self.cache.put("robots:Reddit", known, ROBOTS_TTL_S)
        return known["allowed"]

    async def _document(self, url):
        """The address itself, except for a PDF of arXiv that has a complete web version."""
        if web := papers.web_version(url):
            try:
                d = await self._attempt(web)
                if not (d["doubt"] or d["truncated"]):
                    return d
            except Refused:
                raise
            except Failure:
                pass
        return await self._attempt(url)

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
                async with asyncio.timeout(DOWNLOAD_S):
                    body, kind, final, cut = await self._download(url)
            except TimeoutError:
                raise Failure(f"timed out after {DOWNLOAD_S:.0f} s", archivable=True) from None
            except httpx.TooManyRedirects:
                raise Failure("too many redirects") from None
            except (httpx.HTTPError, httpx.InvalidURL) as e:
                raise Failure(f"connection failed: {type(e).__name__}", archivable=True) from None
        d = await self._extract(parse, body) if parse else await self._extract(extract, body, kind, final)
        if d["type"] == "html" and not d["doubt"]:
            d["doubt"] = papers.after_doi(url, body, d["text"], final)
        return {"url": url, "final_url": final, "title": d["title"], "content": d["text"], "type": d["type"], "via": "http",
                "fetched_at": int(time.time()), "truncated": d["truncated"] or cut, "doubt": d["doubt"]}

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

    async def _extract(self, fn, *args):
        try:
            return await self.workers.run(fn, *args, timeout=EXTRACT_S)
        except TimeoutError:
            raise Failure("page too complex to extract") from None
        except ValueError as e:
            raise Failure(str(e)[:200], archivable=True) from None
        except Exception as e:
            raise Failure(f"page could not be extracted: {type(e).__name__}") from None

    async def read(self, url, query="", max_chars=12_000, offset=0, fresh=False):
        """A window of the page or, given a `query`, its most relevant passages. Raises Failure."""
        d = await self.page(url, fresh=fresh)
        text = d.pop("content")
        d["total_chars"] = len(text)
        if query.strip():
            def pick():
                pieces = split(text, d["title"])
                return [t for _, t in sorted(select(query, pieces, max_chars))]
            if chosen := await asyncio.to_thread(pick):
                return {**d, "content": "\n\n[...]\n\n".join(chosen), "selection": "passages"}
        end = min(len(text), offset + max_chars)
        return {**d, "content": text[offset:end], "selection": "window", "offset": offset,
                "next_offset": end if end < len(text) else None}

    async def add_passages(self, query, results, pages=6, budget=SEARCH_CHARS, deadline=5.0):
        """Reads `pages` of the first results and adds `passages` to them. A few more are downloaded ahead, in case one fails or is slow.
        Whatever does not arrive in time is left out."""
        t0 = time.monotonic()
        end = t0 + deadline
        queue, running, read, failed = self._readable(results), {}, [], 0

        def start():
            if r := next(queue, None):
                running[asyncio.create_task(self._page_or_none(r["url"]))] = r
        for _ in range(pages + pages // SPARE):
            start()
        while running and len(read) < pages and (left := end - time.monotonic()) > 0:
            done, _ = await asyncio.wait(running, timeout=left, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                r = running.pop(t)
                if t.exception() is None and (d := t.result()) and d.get("doubt") != MENUS:
                    read.append((r, d))
                else:
                    failed += 1
                    if len(running) + len(read) < pages:
                        start()
            if read and len(read) >= ENOUGH * min(pages, len(read) + len(running)):
                now = time.monotonic()
                end = min(end, now + max(now - t0, LAST_CALL_S))
        for t in running:
            t.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        read = read[:pages]
        failed += min(len(running), pages - len(read))

        def pick():
            pieces = [(r, d, p) for r, d in read for p in split(d["content"], d["title"])]
            return [(*pieces[i][:2], text) for i, text in select(query, [p for *_, p in pieces], budget)]
        for r, d, text in await asyncio.to_thread(pick) if read else ():
            r.setdefault("passages", []).append(text)
            if d.get("doubt"):
                r["note"] = d["doubt"]
        return {"read": len(read), "failed": failed, "seconds": round(time.monotonic() - t0, 2)}

    def _readable(self, results):
        """The results worth a read, in order. From a site that takes slow visitors, only one, and only if it is its turn."""
        used = set()
        for r in results:
            host = urlsplit(r["url"]).hostname or ""
            if NO_TEXT.search(host) or self.unreadable.get(host, (0, 0))[1] >= time.monotonic():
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
        """For searches: no archive, and sites that keep refusing are remembered so the next result gets the slot."""
        host = urlsplit(url).hostname
        try:
            d = await self.page(url, archive=False, patience=0)
        except Failure as e:
            if not REFUSES.search(str(e)):      # a timeout may be our own connection
                return None
            n = self.unreadable.get(host, (0, 0))[0] + 1
            if len(self.unreadable) > 5000:
                self.unreadable.clear()
            self.unreadable[host] = (n, time.monotonic() + SKIP_S if n >= SKIP_AFTER else 0)
            return None
        self.unreadable.pop(host, None)
        return d
