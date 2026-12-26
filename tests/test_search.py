"""Searching, with fake engines: no network."""
import contextlib
import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from miga import search as s


class Clock:
    t = 1000.0
    def __call__(self): return self.t
    def sleep(self, n): self.t += n


def results(*engines):
    return [{"url": "http://x", "title": "rosenblatt award", "content": "", "engines": list(engines)}]


def fine(engines):
    return {"results": results(*engines), "unresponsive_engines": []}


class SearchTest(unittest.TestCase):
    def setUp(self):
        still = mock.patch.object(s, "SHARE_S", 0)
        still.start()
        self.addCleanup(still.stop)

    def make(self, answer, pace=None, store=None):
        self.clock, self.calls = Clock(), []
        def query(q, engines, extra):
            self.calls.append((self.clock.t, *engines))
            return answer(engines)
        self.scheduler = s.Scheduler(pace or {"a": 1, "b": 10}, self.clock, store)
        return s.Search(self.scheduler, self.cache("searches", 3600), query, self.clock.sleep)

    def asked(self):
        """Who was asked at each moment. Every engine gets its own request."""
        self.assertTrue(all(len(c) == 2 for c in self.calls))
        return ["".join(sorted(n for t, n in self.calls if t == when)) for when in sorted({t for t, _ in self.calls})]

    def cache(self, *a, **k):
        c = s.Cache(":memory:", *a, **k)
        self.addCleanup(c.close)
        return c

    def test_results_that_nobody_can_open_are_a_failure_of_their_engine(self):
        """As Brave gives them, and SearXNG after it."""
        hidden = [{**r, "url": f"http:///go/v1/AYrRRkUg{i}"} for i, r in enumerate(results("a") * 6)]
        video = [{**r, "url": "https://video.example/1"} for r in results("a")]

        class SearXNG:
            def get(self, path):
                if "engines=a" in path:
                    return json.dumps({"results": hidden + video, "unresponsive_engines": []})
                return json.dumps(fine(["b"]))
        x = self.make(lambda engines: s.query_searxng(SearXNG(), "rosenblatt award", engines, {}), {"a": 1, "b": 1})
        d = x.search({"q": "rosenblatt award"})
        self.assertEqual({r["url"] for r in d["results"]}, {"http://x", "https://video.example/1"})
        self.assertEqual(d["unresponsive_engines"], [["a", s.HIDDEN]])
        self.assertTrue(self.scheduler.resting("a"))
        self.assertFalse(self.scheduler.resting("b"))

    def test_what_remains_of_an_engine_that_hides_the_rest_is_not_enough(self):
        """Brave's videos do come with an address. When it was the first to answer, six of them passed for all that there was."""
        def answer(engines):
            if engines == ["a"]:
                self.clock.t += 2
                return {**self.many("a"), "unresponsive_engines": [["a", s.HIDDEN]]}
            time.sleep(.2)
            return self.many("b")
        for free_in in (0, s.GRACE_S + .1):         # the second time "a" is asked alone, and "b" is free when it answers
            with self.subTest(free_in=free_in), mock.patch.object(s, "LATE_S", .05):
                x = self.make(answer, {"a": 1, "b": 1})
                self.scheduler.engines["b"].free_at = self.clock.t + free_in
                d = x.search({"q": "rosenblatt award"})
                self.assertEqual(({e for r in d["results"] for e in r["engines"]}, d["unresponsive_engines"]), ({"a", "b"}, [["a", s.HIDDEN]]))

    def test_pace_per_engine(self):
        x = self.make(fine)
        for i in range(3):
            x.search({"q": "abc"[i]})
        self.assertEqual(self.asked(), ["ab", "a", "a"])
        self.assertEqual(self.clock.t, 1002)       # waited for "a" twice, 1 s each

    def test_waits_briefly_for_a_second_engine(self):
        x = self.make(fine)
        self.scheduler.engines["b"].free_at = self.clock.t + 1
        x.search({"q": "x"})
        self.assertEqual((self.asked(), self.clock.t), (["a", "b"], 1001))
        self.assertEqual(self.scheduler.engines["a"].free_at, 1001)         # it was not held until "b" came: whoever comes next finds it free

    def test_the_last_one_to_be_asked_has_as_long_as_the_others(self):
        x = self.timed({"a": .1, "b": .5}, {"a": self.many("a"), "b": self.many("b")})
        x.sleep = time.sleep
        self.scheduler.engines["b"].free_at = self.clock.t + .3
        with mock.patch.object(s, "LATE_S", .1):         # "a" answers long before "b" is asked, and that must not leave "b" out
            self.assertEqual(x.search({"q": "rosenblatt award"})["unresponsive_engines"], [["b", s.LATE]])
        self.clock.t += 9
        self.scheduler.engines["b"].free_at = self.clock.t + .3
        with mock.patch.object(s, "LATE_S", .8):
            self.assertEqual({e for r in x.search({"q": "award rosenblatt"})["results"] for e in r["engines"]}, {"a", "b"})

    def test_with_two_engines_free_nobody_waits_for_a_third(self):
        x = self.make(fine, {"a": 1, "b": 1, "c": 15})
        self.scheduler.engines["c"].free_at = self.clock.t + 1
        x.search({"q": "x"})
        self.assertEqual((self.asked(), self.clock.t), (["ab"], 1000))
        self.assertEqual(self.scheduler.engines["c"].requests, 0)           # and it keeps its turn
        self.clock.t = 1002
        self.scheduler.engines["b"].free_at = self.clock.t + 1
        self.scheduler.engines["c"].free_at = self.clock.t + 1.4
        x.search({"q": "y"})
        self.assertEqual((self.asked()[1:], self.clock.t), (["ab"], 1003))          # with one free, only for the first to come
        self.clock.t = 1010
        self.scheduler.engines["b"].odd = 1             # it has just answered something else: not one to count on
        self.scheduler.engines["c"].free_at = self.clock.t + 1
        x.search({"q": "z"})
        self.assertEqual((self.asked()[2:], self.clock.t), (["abc"], 1011))

    def together(self, n, pace, answer=None):
        x = self.make(answer or (lambda e: (time.sleep(.2), self.many(e[0]))[1]), pace)
        x.sleep = time.sleep
        threads = [threading.Thread(target=x.search, args=({"q": f"rosenblatt award {i}"},)) for i in range(n)]
        with mock.patch.object(s, "SHARE_S", .1):
            [t.start() for t in threads]; [t.join() for t in threads]
        return sorted(n for _, n in self.calls)

    def test_searches_sent_together_share_the_engines(self):
        four = {"yahoo": 60, "yandex": 60, "duckduckgo": 60, "brave": 60}
        self.assertEqual(self.together(1, four), sorted(four))      # alone, it asks them all
        self.assertEqual(self.together(4, four), sorted(four))      # before, the first took them all and the others had to wait
        self.assertEqual(self.together(2, {"yahoo": 2, "yandex": 1}), ["yahoo", "yandex"])

    def test_who_is_asked_first(self):
        sch = s.Scheduler({"yandex": 1, "duckduckgo": 1, "yahoo": 1}, Clock())
        sch.engines["duckduckgo"].failures = 1          # it may still be blocking us
        self.assertEqual([sch.take(list(sch.engines))[0] for _ in range(3)], ["yahoo", "yandex", "duckduckgo"])

    def test_one_that_is_enough_alone_does_not_wait_for_company(self):
        for first, asked in (("yahoo", ["yahoo"]), ("c", ["b", "c"])):
            x = self.make(lambda e: self.many(e[0]), {first: 5, "b": 5})
            self.scheduler.engines["b"].free_at = self.clock.t + 1
            x.search({"q": "rosenblatt award"})
            self.assertEqual(sorted(n for _, n in self.calls), asked)

    def test_one_that_is_alone_and_hangs_gets_company(self):
        x = self.timed({"yahoo": 9, "b": .1}, {"yahoo": self.many("yahoo"), "b": self.many("b")})
        x.sleep = time.sleep
        self.scheduler.engines["b"].free_at = self.clock.t + 1       # so "yahoo" goes alone
        t = time.monotonic()
        with mock.patch.object(s, "GRACE_S", .2), mock.patch.object(s, "LATE_S", .1), mock.patch.object(self.scheduler, "clock", lambda: self.clock.t + 2 * (time.monotonic() - t > .1)):
            d = x.search({"q": "rosenblatt award"})
        self.assertEqual({e for r in d["results"] for e in r["engines"]}, {"b"})
        self.assertLess(time.monotonic() - t, 3)

    def test_one_that_is_alone_and_finds_little_gets_company(self):
        x = self.make(lambda e: self.many(e[0], 1 if e == ["yahoo"] else 6), {"yahoo": 5, "b": 5})
        self.scheduler.engines["b"].free_at = self.clock.t + .5
        query, x.query = x.query, lambda *a: (setattr(self.clock, "t", self.clock.t + .7), query(*a))[1]
        self.assertEqual({e for r in x.search({"q": "rosenblatt award"})["results"] for e in r["engines"]}, {"yahoo", "b"})

    def test_who_waits_for_an_engine_that_begins_to_rest_does_not_ask_it(self):
        x = self.make(lambda e: self.many(e[0]), {"a": 5, "b": 5})
        a, b = (self.scheduler.engines[n] for n in "ab")
        a.free_at, b.free_at = self.clock.t + 1, self.clock.t + 9
        sleep, x.sleep = x.sleep, lambda seconds: (sleep(seconds), self.scheduler.refused("a", "CAPTCHA") if not a.rests else None)
        x.search({"q": "rosenblatt award"})
        self.assertEqual([n for _, n in self.calls], ["b"])
        self.assertGreaterEqual(a.free_at, self.clock.t + 100)

    def test_a_decoy_is_noticed_even_if_the_engine_was_alone(self):
        x = self.make(self.decoys("yahoo"), {"yahoo": 5, "b": 5})
        for i, cooling in enumerate((False, True)):
            self.clock.t += 100
            self.scheduler.engines["b"].free_at = self.clock.t + 2
            self.scheduler.engines["yahoo"].odd = i         # one like this is not asked alone if it can be avoided; here it cannot
            d = x.search({"q": f"rosenblatt award {i}"})
            self.assertEqual([r["title"] for r in d["results"]], ["rosenblatt award"])
            self.assertEqual((self.scheduler.engines["yahoo"].odd, self.scheduler.engines["yahoo"].cooling), (i + 1, cooling))

    def test_cache_skips_empty_answers(self):
        x = self.make(fine)
        self.assertFalse(x.search({"q": "Hello  world"})["cached"])
        self.assertTrue(x.search({"q": "hello world"})["cached"])
        self.assertFalse(x.search({"q": "hello world", "language": "es"})["cached"])
        x = self.make(lambda e: {"results": [], "unresponsive_engines": []})
        x.search({"q": "x"})
        self.assertFalse(x.search({"q": "x"})["cached"])

    def test_cache_expires_and_stays_bounded(self):
        c = self.cache("t", 60, max_rows=3)
        c.put("old", 1, ttl=-1)
        self.assertIsNone(c.get("old"))
        for i in range(6):
            c.purge_at = 0
            c.put(str(i), i, ttl=100 + i)
            c.writer.submit(int).result()       # once it is written
        self.assertEqual([c.get(str(i)) for i in range(6)], [None, None, None, 3, 4, 5])

    def test_a_busy_disk_does_not_hold_up_a_search(self):
        with tempfile.TemporaryDirectory() as folder:
            c = s.Cache(os.path.join(folder, "cache.db"), "t", 60)
            self.assertEqual([c.writes.execute(f"PRAGMA {p}").fetchone()[0] for p in ("journal_mode", "synchronous")], ["wal", 1])       # 1: only waits now and then
            c.put("before", 0)
            c.writer.submit(int).result()
            free = threading.Event()
            c.writer.submit(free.wait, 10)      # and this is now
            x, t = {"a": [1]}, time.monotonic()
            c.put("x", {"a": [0]})
            c.put("x", x)
            x["a"].append(2)                    # as a search does, with the passages
            c.put("gone", 1, ttl=-1)
            self.assertEqual([c.get(k) for k in ("before", "x", "gone")], [0, {"a": [1]}, None])
            self.assertLess(time.monotonic() - t, 5)
            free.set()
            c.close()
            self.assertEqual(c.new, {})
            c = s.Cache(os.path.join(folder, "cache.db"), "t", 60)
            self.assertEqual([c.get(k) for k in ("before", "x", "gone")], [0, {"a": [1]}, None])
            c.close()

    def test_what_waits_for_the_disk_goes_by_length_and_has_a_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            pages, rests = (s.Cache(os.path.join(folder, "cache.db"), t, 60) for t in ("pages", "rests"))
            free, wrote = threading.Event(), []
            pages.writer.submit(free.wait, 10)
            with mock.patch.object(s.Cache, "_write", lambda c, row: wrote.append(row[0])), mock.patch.object(s, "MOST_WAITING", 4):
                for i in range(4):
                    pages.put(f"page {i}", "x" * (1000 + i))
                rests.put("brave", "rests")         # there is no room, and the longest one is let go
                self.assertIsNone(pages.get("page 3"))
                free.set()
                pages.writer.submit(int).result()
            self.assertEqual(wrote, ["brave", "page 0", "page 1", "page 2"])
            stuck = threading.Event()
            pages.writer.submit(stuck.wait, 10)
            pages.put("page", "x" * 2000)
            pages.put("door", "closed")
            t = time.monotonic()
            with mock.patch.object(s, "CLOSE_S", .1):       # whoever stops Miga does not wait for ever
                pages.close()
            self.assertLess(time.monotonic() - t, 5)
            pages = s.Cache(os.path.join(folder, "cache.db"), "pages", 60)
            self.assertEqual([pages.get(k) for k in ("page", "door")], [None, "closed"])        # but what is short is not lost
            stuck.set()
            pages.close()
            rests.close()

    def test_a_cache_that_cannot_be_written_is_no_reason_to_fail(self):
        c = self.cache("t", 60)
        c.db.execute("DROP TABLE t")
        with contextlib.redirect_stderr(io.StringIO()) as said:
            c.put("x", 1)
            c.writer.submit(int).result()
        self.assertEqual((c.new, said.getvalue()), ({}, "Not kept in the cache: no such table: t\n"))

    def test_cooldown_depends_on_the_failure_and_grows(self):
        for reason, first, second, longest in (("CAPTCHA", 180, 360, 3600), ("HTTP error", 60, 120, 3600), ("timeout", 3, 6, 3600)):
            with self.subTest(reason):
                x = self.make(lambda e: {"results": results("a"), "unresponsive_engines": [["b", reason]] if "b" in e else []}, {"a": 1, "b": 1})
                b = self.scheduler.engines["b"]
                for i, rest in enumerate((first, second)):
                    x.search({"q": f"award {i}"})
                    self.assertEqual(b.free_at, self.clock.t + rest)
                    self.clock.t += rest + 1
                for i in range(8):
                    self.clock.t += 4000
                    x.search({"q": f"award z{i}"})
                self.assertEqual(b.free_at, self.clock.t + longest)
                self.assertTrue(x.health()["ok"])      # "a" still serves

    def everyone(self, scheduler):
        first, _ = scheduler.take(["a", "b"])
        return [first, *scheduler.company(first, ["a", "b"])]

    def let_fail(self, scheduler, clock, times, everyone=False):
        for _ in range(times):
            used = self.everyone(scheduler)
            scheduler.record(used, [] if everyone else [{"url": "u", "engines": ["a"]}],
                             {n: "timeout" for n in used if everyone or n == "b"}, "q")
            clock[0] += 4000

    def test_our_own_network_failing_is_not_a_block(self):
        t = [0.0]
        for everyone, longest in ((True, 10), (False, 3600)):
            sch = s.Scheduler({"a": 1, "b": 1}, clock=lambda: t[0])
            self.let_fail(sch, t, 12, everyone)
            self.assertEqual(sch.engines["b"].free_at, t[0] - 4000 + longest)

    def test_a_block_slows_the_engine_down_and_success_speeds_it_up_again(self):
        t, store = [0.0], self.cache("cooldowns", 7200)
        sch = s.Scheduler({"a": 1, "b": 2}, clock=lambda: t[0], store=store)
        self.let_fail(sch, t, 4)                                      # the first two failures may be a hiccup
        self.assertEqual(sch.engines["b"].slowdown, 4)
        self.assertEqual(s.Scheduler({"b": 2}, store=store).engines["b"].slowdown, 4)
        sch.take(["b"])
        self.assertEqual(sch.engines["b"].free_at, t[0] + 8)
        for _ in range(60):
            sch.record(["b"], [{"url": "u", "engines": ["b"]}], {}, "q")
        self.assertEqual(sch.engines["b"].slowdown, 1)

    def test_searches_already_on_their_way_do_not_count_twice(self):
        sch = s.Scheduler({"a": 1, "b": 1}, clock=lambda: 0.0)
        self.everyone(sch)
        for _ in range(3):
            sch.record(["a", "b"], [{"url": "u", "engines": ["a"]}], {"b": "CAPTCHA"}, "q")
        self.assertEqual(sch.engines["b"].failures, 1)

    def test_suspended_is_not_a_new_failure(self):
        x = self.make(lambda e: {"results": results("a"), "unresponsive_engines": [["b", "Suspended: CAPTCHA"]]})
        x.search({"q": "x"})
        b = self.scheduler.engines["b"]
        self.assertEqual((b.failures, b.free_at), (0, self.clock.t + 60))

    def test_cooldown_survives_a_restart(self):
        store = self.cache("cooldowns", 7200)
        x = self.make(lambda e: {"results": results("a"), "unresponsive_engines": [["b", "CAPTCHA"]]}, store=store)
        x.search({"q": "x"})
        again = s.Scheduler({"a": 1, "b": 10}, self.clock, store).status()
        self.assertFalse(again["b"]["available"])
        self.assertAlmostEqual(again["b"]["cooldown_s"], 180, delta=2)
        self.assertTrue(again["a"]["available"])

    def test_an_engine_that_hangs_does_not_use_up_every_round(self):
        """It rests 3 s, so it is free again before the one that works."""
        for free, asked, found in ((15, ["a", "a", "b"], True), (21, ["a", "a"], False)):       # and nobody waits forever
            with self.subTest(free):
                x = self.make(lambda e: fine(e) if "b" in e else {"results": [], "unresponsive_engines": [["a", "timeout"]]})
                self.scheduler.engines["b"].free_at = self.clock.t + free
                d = x.search({"q": "x"})
                self.assertEqual((self.asked(), bool(d["results"])), (asked, found))
                self.assertLessEqual(self.clock.t, 1000 + s.MAX_WAIT_S)
                self.assertIn(["a", "timeout"], d["unresponsive_engines"])

    def test_with_something_to_show_there_is_no_third_round(self):
        x = self.make(lambda e: self.junk(engine="a") if "a" in e else fine(e), {"a": 1, "b": 1, "c": 1})
        self.scheduler.engines["b"].free_at = self.scheduler.engines["c"].free_at = self.clock.t + 7
        self.assertTrue(x.search({"q": "x"})["results"])
        self.assertEqual(self.asked(), ["a"])

    def test_second_round(self):
        x = self.make(lambda e: fine(e) if "b" in e else {"results": [], "unresponsive_engines": [["a", "timeout"]]})
        self.scheduler.engines["b"].free_at = self.clock.t + 2
        d = x.search({"q": "x"})
        self.assertEqual(self.asked(), ["a", "b"])
        self.assertTrue(d["results"])
        self.assertEqual(d["unresponsive_engines"], [["a", "timeout"]])

    def test_one_slow_answer_is_asked_again_in_the_same_search(self):
        slow = [["a", "timeout"]]
        x = self.make(lambda e: {"results": [], "unresponsive_engines": [slow.pop()]} if slow else fine(e))
        self.scheduler.engines["b"].free_at = self.clock.t + 15
        d = x.search({"q": "x"})
        self.assertEqual((self.asked(), self.clock.t), (["a", "a"], 1003))
        self.assertEqual((len(d["results"]), d["unresponsive_engines"]), (1, []))

    def decoys(self, *odd):
        """Engines that answer with the results of another search, or with none, while the rest work."""
        def answer(engines):
            good = [r for e in engines if e not in odd for r in results(e)]
            return self.junk(*good, engine=odd[0]) if odd[0] in engines else {"results": good, "unresponsive_engines": []}
        return answer

    def test_an_engine_that_keeps_answering_something_else_is_blocking_us(self):
        for q, rests in (("rosenblatt award {}", True), ('"rosenblatt award" {}', False), ("site:a.org rosenblatt award {}", False), ("rosenblatt award 奖 {}", False)):
            with self.subTest(q):
                x = self.make(self.decoys("b"), {"a": 1, "b": 1})
                b = self.scheduler.engines["b"]
                d = x.search({"q": q.format(1)})
                self.assertEqual(([r["title"] for r in d["results"]], b.cooling), (["rosenblatt award"], False))   # once may be chance
                self.clock.t += 5
                d = x.search({"q": q.format(2)})
                self.assertEqual((b.cooling, d["unresponsive_engines"]), (rests, [["b", s.DECOY]] if rests else []))
        x = self.make(self.decoys("b"), {"a": 1, "b": 1})
        b = self.scheduler.engines["b"]
        for i, rest in enumerate((0, 180, 360, 720)):       # each time longer, until it answers what was asked
            self.clock.t = max(self.clock.t, b.free_at) + 1
            x.search({"q": f"rosenblatt award {i}"})
            self.assertEqual(b.free_at - self.clock.t, rest or 1)
        x.query = lambda q, engines, extra: fine(engines)
        self.clock.t += 721
        x.search({"q": "rosenblatt award"})
        self.assertEqual((b.odd, b.failures, b.cooling), (0, 0, False))

    def test_an_engine_that_answers_something_else_does_not_put_the_blame_on_the_others(self):
        def answer(engines):
            return self.junk(engine="b") | {"unresponsive_engines": [["a", "timeout"]] if "a" in engines else []}
        x = self.make(answer, {"a": 1, "b": 1})
        for i in range(6):
            self.clock.t += 100
            x.search({"q": f"rosenblatt award {i}"})
        self.assertLessEqual(self.scheduler.engines["a"].free_at - self.clock.t, 60)

    def test_everything_blocked(self):
        x = self.make(lambda e: {"results": [], "unresponsive_engines": [[n, "too many requests"] for n in e]})
        x.search({"q": "x"})
        self.assertFalse(x.health()["ok"])
        before = len(self.calls)
        d = x.search({"q": "y"})
        self.assertIn("too many requests", s.outage(d))     # still says why, not just "resting"
        self.assertEqual(len(self.calls), before)           # does not insist while engines rest

    def test_a_short_network_drop_is_forgiven_quickly(self):
        down = [True]
        x = self.make(lambda e: {"results": [], "unresponsive_engines": [[n, "timeout"] for n in e]} if down[0] else fine(e))
        for i in range(20):
            x.search({"q": f"off{i}"})
            self.clock.t += 60
        down[0] = False
        self.clock.t += 61
        self.assertTrue(x.search({"q": "back"})["results"])


    def test_a_long_network_drop_does_not_outlive_itself(self):
        down = [True]
        x = self.make(lambda e: {"results": [], "unresponsive_engines": [[n, "HTTP connection error"] for n in e]} if down[0] else fine(e))
        for i in range(20):
            self.assertFalse(x.search({"q": f"award {i}"})["results"])
            self.clock.t += 15
        down[0], back = False, self.clock.t
        self.assertTrue(x.search({"q": "award"})["results"])
        self.assertLessEqual(self.clock.t - back, 10)
    def test_outage_is_not_an_empty_answer(self):
        self.assertIn("CAPTCHA", s.outage({"results": [], "unresponsive_engines": [["a", "CAPTCHA"]]}))
        self.assertIsNone(s.outage({"results": [], "unresponsive_engines": []}))
        self.assertIsNone(s.outage({"results": results("a"), "unresponsive_engines": [["b", "429"]]}))

    def test_searxng_down_does_not_punish_engines(self):
        for error in (OSError("refused"), http.client.IncompleteRead(b"")):
            with self.subTest(error):
                def broken(e): raise error
                x = self.make(broken)
                self.assertIn("searxng", x.search({"q": "x"})["unresponsive_engines"][0][1])
                self.assertEqual(self.scheduler.engines["a"].failures, 0)

    def test_bad_requests(self):
        for p in ({"q": " "}, {"q": "x", "engines": "a,wikipedia"}, {"q": "x", "format": "html"}, {"q": "x", "categories": "images"}):
            with self.assertRaises(s.BadRequest, msg=p):
                self.make(fine).search(p)

    def test_identical_searches_go_out_once(self):
        def slow(e):
            time.sleep(0.05)
            return fine(e)
        x = self.make(slow)
        threads = [threading.Thread(target=x.search, args=({"q": "x"},)) for _ in range(8)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(self.asked(), ["ab"])
        self.assertEqual((len(self.calls), x.in_flight), (2, {}))

    def junk(self, *good, engine="a"):
        """Engine "a" answers with something else; "b", with what was asked."""
        other = [{"url": "http://j", "title": "Best fishing videos", "content": "carp and pike", "engines": [engine]}]
        return {"results": other + list(good), "unresponsive_engines": []}

    def test_a_result_that_shares_nothing_with_the_query_is_left_out(self):
        d = self.make(lambda e: self.junk(*results("a"))).search({"q": "Rosenblatt award 2010"})
        self.assertEqual(([r["title"] for r in d["results"]], d["left_out"]), (["rosenblatt award"], 1))
        self.assertNotIn("may not be about", s.warnings(d))

    def test_if_nothing_is_about_the_query_the_other_engines_are_asked(self):
        x = self.make(lambda e: fine(e) if "b" in e else self.junk())
        self.scheduler.engines["b"].free_at = self.clock.t + 5
        d = x.search({"q": "Rosenblatt award 2010"})
        self.assertEqual(self.asked(), ["a", "b"])
        self.assertEqual([r["title"] for r in d["results"]], ["rosenblatt award"])

    def test_one_engine_alone_must_find_more_than_a_part_of_what_was_asked(self):
        part = {"results": [{"url": "http://p", "title": "The award", "content": "", "engines": ["a"]}], "unresponsive_engines": []}     # one word of three
        for free_in, asked, title in ((3, ["a", "b"], "rosenblatt award"), (30, ["a"], "The award")):
            with self.subTest(free_in):
                x = self.make(lambda e: fine(e) if "b" in e else part)
                self.scheduler.engines["b"].free_at = self.clock.t + free_in
                d = x.search({"q": "Rosenblatt award 2010"})
                self.assertEqual((self.asked(), [r["title"] for r in d["results"]]), (asked, [title]))
        x = self.make(lambda e: {**part, "results": [r | {"engines": e} for r in part["results"]]}, {"a": 1, "b": 1, "c": 1})
        self.scheduler.engines["c"].free_at = self.clock.t + 3
        x.search({"q": "Rosenblatt award 2010"})
        self.assertEqual(self.asked(), ["ab"])          # two that agree on it are taken at their word

    def test_if_they_do_no_better_the_agent_is_warned_and_nothing_is_hidden(self):
        x = self.make(lambda e: self.junk(engine=e[0]))
        d = x.search({"q": "Rosenblatt award 2010"})
        self.assertEqual(len(d["results"]), 1)
        self.assertRegex(s.warnings(d), "may not be about your query: the closest one has only 0%")


    def many(self, engine, n=6):
        return {"results": [{"url": f"http://{engine}{i}", "title": f"rosenblatt award {i}", "content": "", "engines": [engine]} for i in range(n)], "unresponsive_engines": []}

    def timed(self, delays, answers):
        def answer(engines):
            time.sleep(delays[engines[0]])
            return answers[engines[0]]
        return self.make(answer, {"a": 1, "b": 1})

    def wait_for(self, what):
        for _ in range(100):
            if what():
                return
            time.sleep(.02)
        self.fail("it never happened")

    def test_an_engine_that_hangs_does_not_hold_up_the_others(self):
        for late, rests in ((self.many("b"), False), ({"results": [], "unresponsive_engines": [["b", "CAPTCHA"]]}, True)):
            with self.subTest(rests=rests), mock.patch.object(s, "LATE_S", .1):
                x = self.timed({"a": 0, "b": .6}, {"a": self.many("a"), "b": late})
                t = time.monotonic()
                d = x.search({"q": "rosenblatt award"})
                self.assertLess(time.monotonic() - t, .5)
                self.assertEqual({e for r in d["results"] for e in r["engines"]}, {"a"})
                self.assertEqual(d["unresponsive_engines"], [["b", s.LATE]])
                b = self.scheduler.engines["b"]
                self.assertEqual((b.served, b.cooling, b.failures), (0, False, 0))       # nothing is held against it for being slow...
                self.wait_for(lambda: b.cooling if rests else b.served)                  # ...and what it answers in the end counts
                self.assertEqual((b.served, b.failures), (0, 1) if rests else (1, 0))

    def test_an_engine_that_never_answers_does_not_use_up_the_threads_of_the_others(self):
        free = threading.Event()
        self.addCleanup(free.set)
        x = self.make(lambda e: self.many("a") if e == ["a"] else (free.wait(5), self.many("b"))[1], {"a": 0, "b": 0})
        with mock.patch.object(s, "LATE_S", 0):
            for i in range(70):
                t = time.monotonic()
                self.assertTrue(x.search({"q": f"rosenblatt award {i}"})["results"])
                self.assertLess(time.monotonic() - t, 1)

    def test_a_late_answer_about_something_else_counts_as_one(self):
        with mock.patch.object(s, "LATE_S", .05):
            x = self.timed({"a": 0, "b": .2}, {"a": self.many("a"), "b": self.junk(engine="b")})
            b = self.scheduler.engines["b"]
            for i in (1, 2):
                x.search({"q": f"rosenblatt award {i}"})
                self.wait_for(lambda: b.odd == i)
                self.clock.t += 5
            self.assertEqual((b.error, b.cooling), (s.DECOY, True))

    def test_the_others_are_waited_for_until_one_finds_what_was_asked(self):
        for first in (self.junk(), self.many("a", 2), {"results": [], "unresponsive_engines": [["a", "timeout"]]}):
            with self.subTest(first), mock.patch.object(s, "LATE_S", 0):
                x = self.timed({"a": 0, "b": .2}, {"a": first, "b": self.many("b")})
                self.assertEqual(len([r for r in x.search({"q": "rosenblatt award"})["results"] if r["engines"] == ["b"]]), 6)

    def test_answers_are_put_together_as_searxng_does(self):
        def one(engine, weight, *urls):
            return {"query": "q", "suggestions": [engine, "both"], "answers": [], "unresponsive_engines": [], "results": [
                {"url": u, "title": engine * n, "content": "", "engine": engine, "engines": [engine], "positions": [n], "score": weight / n, "template": "default.html",
                 "publishedDate": "2020" if engine == "b" else None} for n, u in enumerate(urls, 1)]}
        d = s.merge([one("a", 2, "http://x.org/1", "https://x.org/2"), one("b", 1, "https://x.org/3", "https://x.org/1")])
        self.assertEqual([(r["url"], r["score"], r["engines"], r["positions"]) for r in d["results"]],
                         [("https://x.org/1", 6, ["a", "b"], [1, 2]), ("https://x.org/2", 1, ["a"], [2]), ("https://x.org/3", 1, ["b"], [1])])
        self.assertEqual((d["results"][0]["title"], d["results"][0]["publishedDate"]), ("bb", "2020"))       # the longest title, and what the first one lacks
        self.assertEqual((d["query"], d["suggestions"]), ("q", ["a", "both", "b"]))


class Proxy(unittest.TestCase):
    def test_what_is_in_this_machine_is_not_looked_for_through_a_proxy(self):
        """Many computers have one, set in the system or in the terminal."""
        class Answer(BaseHTTPRequestHandler):
            def do_GET(self):
                self.rfile.read(int(self.headers["Content-Length"] or 0))       # left unread, macOS cut 1 connection in 7 before the answer arrived
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"engines": [{"name": "yahoo"}], "result": "here"}).encode())
            do_POST = do_GET
            def log_message(self, *_): pass
        with HTTPServer(("127.0.0.1", 0), Answer) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            here = f"http://127.0.0.1:{server.server_port}"
            env = {k: v for k, v in os.environ.items() if k.lower() != "no_proxy"} | {"HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9", "SEARXNG_URL": here}
            code = ("import sys; from miga import search, stdio; from miga.searxng import SearXNG; x = SearXNG(); "
                    "print(search.loaded_engines(x), search.query_searxng(x, 'q', ['yahoo'], {})['result'], "
                    "stdio.forward({'id': 1, 'method': 'ping'}, sys.argv[1], None))")
            out = subprocess.run([sys.executable, "-c", code, here], env=env, capture_output=True, text=True, timeout=30)
            server.shutdown()
        self.assertRegex(out.stdout + out.stderr, r"^\{'yahoo'\} here \{.*'result': 'here'.*\}\s*$")


if __name__ == "__main__":
    unittest.main()
