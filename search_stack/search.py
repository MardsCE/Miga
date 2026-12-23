"""Search on top of SearXNG: cache, per-engine pacing, cooldowns, and failures that look like failures.

SearXNG sends every query to every engine at once, which is how an instance gets blocked. Here each
query only uses the engines whose turn it is, and an engine that blocks us rests longer every time.
"""
import json
import os
import re
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from collections import deque

SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://searxng:8080")
CACHE_HOURS = float(os.environ.get("CACHE_HOURS", 24))

# Minimum seconds between queries to each engine. The first two tolerate steady use; the others give very good
# results but block early, so they only take part now and then.
PACE = {"yahoo": 2.0, "yandex": 1.0, "duckduckgo": 15.0, "brave": 45.0}
GRACE_S = 1.5       # wait this long for an engine that is about to be free: two engines find more than one
MAX_WAIT_S = 20.0

# Cooldown after a failure, by kind: (first, longest) in seconds. It doubles with each failure in a row.
COOLDOWN = {"network": (10, 60), "error": (60, 900), "block": (180, 3600)}
MAX_SLOWDOWN = 8.0
PASS_THROUGH = ("language", "pageno", "time_range", "safesearch")


class BadRequest(Exception):
    """The caller's mistake (HTTP 400)."""


def failure_kind(reason):
    r = reason.lower()
    if any(w in r for w in ("captcha", "too many requests", "access denied")):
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

    def take(self, names):
        """(reserved engines, seconds to wait before using them). Empty when none is free soon enough."""
        with self.lock:
            now = self.clock()
            engines = [self.engines[n] for n in names]
            ready = [e for e in engines if e.free_at <= now + GRACE_S]
            if not ready:
                first = min(engines, key=lambda e: e.free_at)
                if first.free_at - now > MAX_WAIT_S:
                    return [], first.free_at - now
                ready = [first]
            wait = max(0.0, max(e.free_at for e in ready) - now)
            for e in ready:
                e.free_at = now + wait + e.pace * e.slowdown
                e.cooling = False
                e.requests += 1
            return [e.name for e in ready], wait

    def record(self, used, results, failed, query):
        with self.lock:
            now = self.clock()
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
                    if kind != "block" and n > 1 and any(x not in failed for x in used):
                        kind, n = "block", n - 1    # the others answer and this one keeps failing: it is shutting us out
                    if kind == "block":
                        e.slowdown = min(e.slowdown * 2, MAX_SLOWDOWN)
                    first, longest = COOLDOWN[kind]
                    rest = min(first * 2 ** (n - 1), longest)
                    e.free_at = max(e.free_at, now + rest)
                    if self.store:
                        self.store.put(name, {"failures": e.failures, "error": e.error, "until": time.time() + rest,
                                              "slowdown": e.slowdown})
                    continue
                e.failures, e.error, e.cooling = 0, None, False
                e.slowdown = max(1.0, e.slowdown * 0.97)
                own = [r for r in results if name in r.get("engines", [])]
                if own:
                    e.served += 1
                    e.last_ok = time.time()
                e.coverage.append(coverage(query, own))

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


def coverage(query, results):
    """Share of the query's longer words found in its best result."""
    words = {w for w in re.findall(r"\w+", query.lower()) if len(w) > 3}
    if not words or not results:
        return 0.0
    return max(sum(w in f"{r.get('title')} {r.get('content')}".lower() for w in words) / len(words) for r in results)


class Cache:
    """JSON values by key in a SQLite table, with an expiry and a maximum number of rows."""

    def __init__(self, path, table, ttl, max_rows=20_000):
        self.table, self.ttl, self.max_rows, self.purge_at = table, ttl, max_rows, 0.0
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self.lock = threading.Lock()
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(f"CREATE TABLE IF NOT EXISTS {table} (k TEXT PRIMARY KEY, expires REAL, v TEXT)")

    def close(self):
        with self.lock:
            self.db.close()

    def get(self, key):
        with self.lock:
            row = self.db.execute(f"SELECT v FROM {self.table} WHERE k=? AND expires>?", (key, time.time())).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key, value, ttl=None):
        now = time.time()
        with self.lock:
            self.db.execute(f"INSERT OR REPLACE INTO {self.table} VALUES (?,?,?)",
                            (key, now + (ttl or self.ttl), json.dumps(value, ensure_ascii=False)))
            if now >= self.purge_at:
                self.purge_at = now + 600
                self.db.execute(f"DELETE FROM {self.table} WHERE expires<=?", (now,))
                self.db.execute(f"DELETE FROM {self.table} WHERE k IN (SELECT k FROM {self.table} "
                                "ORDER BY expires DESC LIMIT -1 OFFSET ?)", (self.max_rows,))


def query_searxng(q, engines, extra):
    p = {**extra, "q": q, "format": "json", "engines": ",".join(engines)}
    with urllib.request.urlopen(f"{SEARXNG_URL}/search?{urllib.parse.urlencode(p)}", timeout=25) as r:
        return json.load(r)


class Search:
    def __init__(self, scheduler, cache, query=query_searxng, sleep=time.sleep):
        self.scheduler, self.cache, self.query, self.sleep = scheduler, cache, query, sleep
        self.recent = deque(maxlen=5)          # did the latest real searches return anything?
        self.in_flight, self.lock = {}, threading.Lock()

    def close(self):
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

    def _run(self, q, names, extra, key):
        failed, pending = {}, names
        d = {"query": q, "results": []}
        # If the engines whose turn it was fail or find nothing, a second round asks the rest.
        for _ in range(2):
            if not pending:
                break
            used, wait = self.scheduler.take(pending)
            if not used:
                failed.update({n: self.scheduler.engines[n].error or "resting" for n in pending})
                break
            if wait > 0:
                self.sleep(wait)
            try:
                d = self.query(q, used, extra)
                bad = {n: why for n, why in d.get("unresponsive_engines", []) if n in used}
                self.scheduler.record(used, d["results"], bad, q)
            except (OSError, ValueError) as e:      # SearXNG itself is down: not the engines' fault
                bad = {n: f"searxng: {e!r}"[:120] for n in used}
            failed.update(bad)
            if d["results"]:
                break
            pending = [n for n in pending if n not in used]
        d["unresponsive_engines"] = [[n, why] for n, why in failed.items()]
        self.recent.append(bool(d["results"]))
        if d["results"]:
            self.cache.put(key, d, ttl=3600 if extra.get("time_range") == "day" else None)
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


def selected_engines():
    """PACE limited to ENGINES (comma-separated), when set."""
    wanted = [n.strip() for n in os.environ.get("ENGINES", "").split(",") if n.strip()]
    if unknown := [n for n in wanted if n not in PACE]:
        raise SystemExit(f"ENGINES: unknown {', '.join(unknown)}; available: {', '.join(PACE)}")
    return {n: PACE[n] for n in wanted or PACE}


def loaded_engines():
    with urllib.request.urlopen(f"{SEARXNG_URL}/config", timeout=10) as r:
        return {e["name"] for e in json.load(r)["engines"]}
