"""Search on top of SearXNG: cache, per-engine pacing, cooldowns, and failures that look like failures.

SearXNG sends every query to every engine at once, which is how an instance gets blocked, and answers when the slowest one does.
Here each query only uses the engines whose turn it is, each with a request of its own, and an engine that blocks us rests longer
every time.
"""
import contextlib
import json
import math
import os
import queue
import sqlite3
import sys
import threading
import time
import urllib.parse
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from . import related

CACHE_HOURS = float(os.environ.get("CACHE_HOURS", 24))

# Minimum seconds between queries to each engine. The first two tolerate steady use; the others give very good
# results but block early, so they only take part now and then.
PACE = {"yahoo": 2.0, "yandex": 1.0, "duckduckgo": 15.0, "brave": 45.0}
GRACE_S = 1.5       # with only one free, wait this long for another: on 40 searches Yandex alone brought 26 answers, and with DuckDuckGo 35
MAX_WAIT_S = 20.0   # with nothing to show, a late answer beats none
SECOND_WAIT_S = 6.0  # with something to show already

# Once an engine has found what was asked, the others get this long. Of 122 answers of healthy engines, one came more than half a second behind the
# first; one that hangs took all of its 4 s.
LATE_S, FEW = 0.5, 5
LATE = "slower than the others"

# Cooldown after a failure, by kind: (first, longest) in seconds. It doubles with each failure in a row. When it is the network it may well be ours, and
# then every engine fails at once: when it comes back, the next search must not find them all resting.
COOLDOWN = {"network": (3, 10), "error": (60, 900), "block": (180, 3600)}
MAX_SLOWDOWN = 8.0

# Some engines do not refuse a program: they give it the results of another search, or none. It passes for an answer, and then the others get
# the blame when they fail. On 120 searches with every engine healthy it never happened; twice in a row is taken for a block.
DECOY, DECOYS = "unrelated answers", 2
PASS_THROUGH = ("language", "pageno", "time_range", "safesearch")


# What is on its way to the cache: rows at most, and how long whoever stops Miga waits for them.
MOST_WAITING, CLOSE_S = 100, 3


class BadRequest(Exception):
    """The caller's mistake (HTTP 400)."""


def failure_kind(reason):
    r = reason.lower()
    if any(w in r for w in ("captcha", "too many requests", "access denied", DECOY)):
        return "block"
    if any(w in r for w in ("timeout", "connection", "network", "proxy", "ssl", "protocol")):
        return "network"
    return "error"


class Engine:
    def __init__(self, name, pace):
        self.name, self.pace = name, pace
        self.free_at = 0.0         # monotonic time from which it can be used again
        self.cooling = False
        self.failures = 0          # in a row
        self.odd = 0               # answers in a row with nothing about the query, when another engine did find it
        self.slowdown = 1.0        # multiplies the pace: a block doubles it, each good answer brings it back a little
        self.error = None
        self.last_ok = None
        self.requests = self.served = 0
        self.coverage = deque(maxlen=20)


class Scheduler:
    """Decides which engines may be queried now. State changes happen under a lock; waiting does not."""

    def __init__(self, pace, clock=time.monotonic, store=None):
        self.clock, self.store, self.lock = clock, store, threading.Lock()
        self.engines = {n: Engine(n, p) for n, p in pace.items()}
        for e in self.engines.values():     # a restart must not forget that an engine is blocking us
            if store and (s := store.get(e.name)) and s["until"] > time.time():
                e.failures, e.error, e.cooling, e.slowdown = s["failures"], s["error"], True, s.get("slowdown", 1.0)
                e.free_at = clock() + s["until"] - time.time()

    def take(self, names, patience=MAX_WAIT_S):
        """(reserved engines, seconds to wait before using them). Empty when none is free within `patience`."""
        with self.lock:
            now = self.clock()
            engines = [self.engines[n] for n in names]
            ready = [e for e in engines if e.free_at <= now + GRACE_S]
            if not ready:
                first = min(engines, key=lambda e: e.free_at)
                if first.free_at - now > patience:
                    return [], first.free_at - now
                ready = [first]
            # Two are enough to go ahead. One that has just answered something else does not count: it may be about to be taken for blocked.
            turns = sorted(e.free_at for e in ready if not e.odd) or sorted(e.free_at for e in ready)
            wait = max(0.0, turns[:2][-1] - now)
            ready = [e for e in ready if e.free_at <= now + wait]
            for e in ready:
                e.free_at = now + wait + e.pace * e.slowdown
                e.cooling = False
                e.requests += 1
            return [e.name for e in ready], wait

    def record(self, used, results, failed, query, plain=True, others=0.0):
        """The engines that failed, with the reason: those SearXNG reports, and those that keep answering something else.
        Finding nothing says little of an engine unless the search was `plain`: not every one takes operators, quotes, dates or Chinese.
        `others`: how close to the query the engines that are not in `used` came, when this is about one that answered later."""
        near = {n: related.closest(query, [r for r in results if n in r.get("engines", [])]) for n in used if n not in failed}
        failed = dict(failed)
        with self.lock:
            now, best = self.clock(), max([others, *near.values()])
            for name, n in near.items():
                e = self.engines[name]
                if n >= related.ASK_OTHERS:
                    e.odd = 0
                elif plain and best >= related.FOUND:
                    e.odd += 1
                    if e.odd >= DECOYS:
                        failed[name] = DECOY
            for name in used:
                e = self.engines[name]
                if name in failed:
                    if e.cooling:       # it was already on its way when the failure we counted came in
                        continue
                    e.error, e.cooling = failed[name], True
                    if failed[name].startswith("Suspended"):    # SearXNG did not even ask: not a new failure
                        e.free_at = max(e.free_at, now + 60)
                        continue
                    e.failures += 1
                    kind, n = failure_kind(failed[name]), e.failures
                    if kind != "block" and n > 2 and max([others, *(near.get(x, 0) for x in used if x not in failed)]) >= related.ASK_OTHERS:
                        kind, n = "block", n - 2    # the others find things and this one keeps failing: it is shutting us out
                    if kind == "block":
                        e.slowdown = min(e.slowdown * 2, MAX_SLOWDOWN)
                    first, longest = COOLDOWN[kind]
                    rest = min(first * 2 ** (n - 1), longest)
                    e.free_at = max(e.free_at, now + rest)
                    if self.store:
                        self.store.put(name, {"failures": e.failures, "error": e.error, "until": time.time() + rest,
                                              "slowdown": e.slowdown})
                    continue
                if not e.odd:
                    e.failures, e.error, e.slowdown = 0, None, max(1.0, e.slowdown * 0.97)
                e.cooling = False
                if any(name in r.get("engines", []) for r in results):
                    e.served += 1
                    e.last_ok = time.time()
                e.coverage.append(near[name])
        return failed

    def status(self):
        with self.lock:
            now = self.clock()
            return {
                e.name: {
                    "available": not (e.cooling and e.free_at > now),
                    "cooldown_s": round(max(0.0, e.free_at - now)) if e.cooling else 0,
                    "error": e.error, "requests": e.requests, "served": e.served,
                    "last_ok_s": round(time.time() - e.last_ok) if e.last_ok else None,
                    # Near 0 while returning results means junk: that is how Bing answers bots.
                    "coverage": round(sum(e.coverage) / len(e.coverage), 2) if e.coverage else None,
                } for e in self.engines.values()
            }


class Cache:
    """JSON values by key in a SQLite table, with an expiry and a maximum number of rows. Nobody waits for what is written: every 4 MB SQLite makes
    sure that it is on the disk, which on a busy one took 21 s, and whoever wanted the cache meanwhile waited too, sometimes the whole service."""
    # The same for all of them, because SQLite lets in one at a time: {(cache, key): row} that is not in the file yet, and who takes it there.
    new, handing, writing, writer = {}, threading.Lock(), threading.Lock(), ThreadPoolExecutor(1, "cache")

    def __init__(self, path, table, ttl, max_rows=20_000):
        self.table, self.ttl, self.max_rows, self.purge_at = table, ttl, max_rows, 0.0
        self.db, self.lock = self._open(path), threading.Lock()
        self.db.execute(f"CREATE TABLE IF NOT EXISTS {table} (k TEXT PRIMARY KEY, expires REAL, v TEXT)")
        self.writes = self.db if path == ":memory:" else self._open(path)      # with one of its own, whoever reads does not wait for it

    def _open(self, path):
        db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        db.execute("PRAGMA journal_mode=WAL")
        # Without waiting for the disk at each write. A power cut may lose the last ones, nothing else.
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("PRAGMA cache_size=-256")        # KB, and not 2 MB each: what another one writes empties it, so more is no faster
        return db

    def close(self):
        """Once everything is written or, if the disk takes longer than CLOSE_S, without the longest rows: whoever stops Miga does not wait for ever."""
        with contextlib.suppress(TimeoutError):
            self.writer.submit(int).result(CLOSE_S)     # it goes after what was handed before
        with self.handing:
            for at in [at for at in self.new if at[0] is self]:
                del self.new[at]
        with self.writing:
            self.writes.close()
        with self.lock:
            self.db.close()

    def get(self, key):
        now = time.time()
        if not (row := self.new.get((self, key))):
            with self.lock:
                row = self.db.execute(f"SELECT * FROM {self.table} WHERE k=?", (key,)).fetchone()
        return json.loads(row[2]) if row and row[1] > now else None

    def put(self, key, value, ttl=None):
        row = key, time.time() + (ttl or self.ttl), json.dumps(value, ensure_ascii=False)      # already as text: the caller goes on to change the value
        with self.handing:
            self.new[self, key] = row
            if len(self.new) > MOST_WAITING:        # the disk does not keep up, or another program holds the file: a cache can do without a page
                del self.new[max(self.new, key=self._length)]
        self.writer.submit(self._write_one)

    @classmethod
    def _length(cls, at):
        return len(cls.new[at][2])

    @classmethod
    def _write_one(cls):
        """The shortest first: that an engine rests, or that a site turned us away, does not wait behind the pages, nor is it lost if Miga is killed meanwhile."""
        with cls.writing:
            with cls.handing:
                if not cls.new:         # a newer value took the place of an older one, or it was let go
                    return
                at = min(cls.new, key=cls._length)
                row = cls.new[at]
            try:
                at[0]._write(row)
            except (sqlite3.Error, UnicodeError) as e:      # a full disk, for example. Whoever asked has the answer all the same
                print(f"Not kept in the cache: {e}", file=sys.stderr, flush=True)
            with cls.handing:
                if cls.new.get(at) is row:      # and not a newer one
                    del cls.new[at]

    def _write(self, row):
        now = time.time()
        self.writes.execute(f"INSERT OR REPLACE INTO {self.table} VALUES (?,?,?)", row)
        if now >= self.purge_at:
            self.purge_at = now + 600
            self.writes.execute(f"DELETE FROM {self.table} WHERE expires<=?", (now,))
            self.writes.execute(f"DELETE FROM {self.table} WHERE k IN (SELECT k FROM {self.table} "
                                "ORDER BY expires DESC LIMIT -1 OFFSET ?)", (self.max_rows,))


def query_searxng(searxng, q, engines, extra):
    p = {**extra, "q": q, "format": "json", "engines": ",".join(engines)}
    return json.loads(searxng.get(f"/search?{urllib.parse.urlencode(p)}"))


def merge(answers):
    """The answers of several engines as one, as SearXNG does it: a page that several found adds up its places and counts more."""
    d = {**answers[0]} if answers else {}
    for key in ("answers", "corrections", "infoboxes", "suggestions"):
        if key in d:
            every = [x for a in answers for x in a.get(key, ())]
            d[key] = [x for i, x in enumerate(every) if x not in every[:i]]
    pages = {}
    for a in answers:
        for place, r in enumerate(a["results"], 1):
            places = r.get("positions") or [place]
            weight = r.get("score", 0) / (len(places) * sum(1 / p for p in places)) or 1        # its engine's, set in searxng.yml
            _, *address = urllib.parse.urlsplit(r["url"])
            key = (*address, r.get("template"), r.get("img_src") or "")
            if (first := pages.get(key)) is None:
                pages[key] = [r, places, weight]
                continue
            old, before, times = first
            new = {**r, **{k: v for k, v in old.items() if v not in (None, "")}, "engines": [*dict.fromkeys([*old["engines"], *r["engines"]])]}
            for k in ("title", "content"):
                new[k] = max(old.get(k) or "", r.get(k) or "", key=len)
            if r["url"].startswith("https:"):
                new |= {k: r[k] for k in ("url", "parsed_url") if k in r}
            pages[key] = [new, before + places, times * weight]
    if len(answers) > 1:
        for r, places, weight in pages.values():
            r["positions"], r["score"] = places, weight * len(places) * math.fsum(1 / p for p in places)
    d["results"] = [r for r, *_ in pages.values()]
    if len(answers) > 1:
        d["results"].sort(key=lambda r: -r["score"])
    return d


class Search:
    def __init__(self, scheduler, cache, query, sleep=time.sleep):
        self.scheduler, self.cache, self.query, self.sleep = scheduler, cache, query, sleep
        self.pools = {n: ThreadPoolExecutor(8, n) for n in scheduler.engines}      # one that hangs only uses up its own threads
        self.recent = deque(maxlen=5)          # did the latest real searches return anything?
        self.in_flight, self.lock = {}, threading.Lock()

    def close(self):
        for pool in self.pools.values():
            pool.shutdown(wait=False, cancel_futures=True)
        self.cache.close()
        if self.scheduler.store:
            self.scheduler.store.close()

    def search(self, params):
        q = " ".join(str(params.get("q", "")).split())
        if not q:
            raise BadRequest("q is required")
        if params.get("format", "json") != "json":
            raise BadRequest("only format=json is supported")
        if params.get("categories", "general") not in ("", "general"):
            raise BadRequest("only categories=general is supported")
        names = [n.strip() for n in params.get("engines", "").split(",") if n.strip()]
        # Given an unknown engine, SearXNG silently queries all of them. A clear error is better.
        if unknown := [n for n in names if n not in self.scheduler.engines]:
            raise BadRequest(f"unknown engines: {', '.join(unknown)}; available: {', '.join(self.scheduler.engines)}")
        names = sorted(set(names)) or list(self.scheduler.engines)
        extra = {k: params[k] for k in PASS_THROUGH if params.get(k)}
        key = json.dumps([q.lower(), names, extra], sort_keys=True, ensure_ascii=False)
        # Identical searches at the same time: one goes out, the others wait and read the cache.
        with self.lock:
            turn = self.in_flight.setdefault(key, [threading.Lock(), 0])
            turn[1] += 1
        try:
            with turn[0]:
                if d := self.cache.get(key):
                    return {**d, "cached": True}
                return {**self._run(q, names, extra, key), "cached": False}
        finally:
            with self.lock:
                turn[1] -= 1
                if not turn[1]:
                    del self.in_flight[key]

    def _ask(self, q, used, extra, plain):
        """Each engine on its own, all at once: (what they found together, the ones that failed and why). When one has found what was asked,
        the others get LATE_S more. An answer that comes after that only tells how its engine is doing."""
        answers, lock, best = queue.SimpleQueue(), threading.Lock(), None

        def ask(name):
            try:
                found = self.query(q, [name], extra)
            except Exception as e:      # SearXNG itself is down: not the engine's fault. Whatever it was, somebody is waiting for an answer
                found = {"results": [], "down": f"searxng: {e!r}"[:120]}
            with lock:
                if best is None:
                    return answers.put((name, found))
            if "down" not in found:
                self.scheduler.record([name], found["results"], failures(found), q, plain, best)

        def failures(*found):
            return {n: why for f in found for n, why in f.get("unresponsive_engines", []) if n in used}

        for name in used:
            self.pools[name].submit(ask, name)
        got, end = {}, None
        while len(got) < len(used):
            try:
                name, found = answers.get(timeout=None if end is None else max(0, end - time.monotonic()))
            except queue.Empty:
                break
            got[name] = found
            if end is None and len(found["results"]) >= FEW and related.closest(q, found["results"]) >= related.FOUND:
                end = time.monotonic() + LATE_S
        with lock:
            while not answers.empty():
                got.update([answers.get()])
            down = {n: f["down"] for n, f in got.items() if "down" in f}
            heard = [n for n in used if n in got and n not in down]
            together = merge([got[n] for n in heard])
            best = related.closest(q, together["results"])
        bad = self.scheduler.record(heard, together["results"], failures(*(got[n] for n in heard)), q, plain)
        return together, best, {**bad, **down, **{n: LATE for n in used if n not in got}}

    def _run(self, q, names, extra, key):
        failed, pending, asked, began = {}, names, set(), self.scheduler.clock()
        plain = not ('"' in q or related.OPERATORS.search(q) or related.UNSPACED.search(q) or extra.keys() & {"pageno", "time_range"})
        d = {"query": q, "results": [], "closest": 0.0}
        # If the engines whose turn it was fail, or find nothing to do with the query, a second round asks the rest, and again those that
        # only took too long: one slow answer says little. One that hangs may be free before the one that works, and use up the second round too. So
        # with nothing to show there is a third, for those that nobody has asked, if they are free before the time that a first round may wait.
        for turn in range(3):
            patience = SECOND_WAIT_S if d["results"] else MAX_WAIT_S
            if turn == 2:
                pending, patience = [n for n in pending if n not in asked and not d["results"]], began + MAX_WAIT_S - self.scheduler.clock()
            if not pending:
                break
            used, wait = self.scheduler.take(pending, patience)
            if not used:
                failed.update({n: self.scheduler.engines[n].error or "resting" for n in pending if n not in failed})
                break
            if wait > 0:
                self.sleep(wait)
            found, closest, bad = self._ask(q, used, extra, plain)
            if closest >= related.FOUND:        # what only an engine that answered something else brings would come first
                odd = {n for n in used if self.scheduler.engines[n].odd}
                found["results"] = [r for r in found["results"] if set(r.get("engines", [])) - odd or not r.get("engines")]
            if not d["results"] or closest > d["closest"]:
                d = {"query": q, **found, "closest": round(closest, 2)}
            asked.update(used)
            for n in used:
                failed.pop(n, None)
            failed.update(bad)
            # One engine alone has to do better than two. In 4 of 40 searches Yandex found less than half of the words: it had the answer to one of them,
            # and with DuckDuckGo to three.
            if d["results"] and d["closest"] >= (related.FOUND if len(used) - len(bad) < 2 else related.ASK_OTHERS):
                break
            pending = [n for n in pending if n not in used or bad.get(n) == "timeout"]
        d["unresponsive_engines"] = [[n, why] for n, why in failed.items()]
        # What shares nothing with the query is left out. If that is everything, it stays, with a warning: the engine may have
        # corrected the spelling.
        wanted = related.terms(q)
        if kept := [r for r in d["results"] if related.share(wanted, r) > 0]:
            d["left_out"], d["results"] = len(d["results"]) - len(kept), kept
        self.recent.append(bool(d["results"]))
        if d["results"]:
            self.cache.put(key, d, ttl=600 if d["closest"] < related.ASK_OTHERS else 3600 if extra.get("time_range") == "day" else None)
        return d

    def health(self):
        engines = self.scheduler.status()
        ok = any(e["available"] for e in engines.values()) and (not self.recent or any(self.recent))
        return {"ok": ok, "recent_searches_with_results": list(self.recent), "engines": engines}


def outage(d):
    """The reason, if there are no results because engines failed; None otherwise. Empty without failures is a real "nothing found"."""
    if d["results"] or not d["unresponsive_engines"]:
        return None
    return ", ".join(f"{n} ({why})" for n, why in d["unresponsive_engines"])


def warnings(d):
    """What whoever uses these results should know about them."""
    if not d["results"]:
        return ""
    notes = []
    if d.get("closest", 1) < related.DOUBTFUL:
        notes.append(f"These results may not be about your query: the closest one has only {d['closest']:.0%} of its words. "
                     "Check them before using them, or search with other words.")
    if len(engines := {e for r in d["results"] for e in r.get("engines", [])}) == 1:
        notes.append(f"Only one search engine answered ({engines.pop()}), so there may be more to find.")
    if (p := d.get("pages")) and not p["read"]:
        notes.append("None of the pages could be read, so these are search snippets only.")
    return " ".join(notes)


def selected_engines():
    """PACE limited to ENGINES (comma-separated), when set."""
    wanted = [n.strip() for n in os.environ.get("ENGINES", "").split(",") if n.strip()]
    if unknown := [n for n in wanted if n not in PACE]:
        raise SystemExit(f"ENGINES: unknown {', '.join(unknown)}; available: {', '.join(PACE)}")
    return {n: PACE[n] for n in wanted or PACE}


def loaded_engines(searxng):
    return {e["name"] for e in json.loads(searxng.get("/config"))["engines"]}
