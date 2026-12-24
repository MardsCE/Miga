"""Reddit's robots.txt excludes programs, so with the default settings not a single request may reach it."""
import os
import subprocess
import sys
import unittest

import httpx

from miga import reader as r
from miga import social as s
from tests.test_reader import PAGE, Base, reply
from tests.test_social import LINK, POST

POST_PATH = "/r/boats/comments/abc123/leaking_hull/"
ADDRESSES = [
    *(f"https://{host}{POST_PATH}" for host in (
        "www.reddit.com", "reddit.com", "old.reddit.com", "new.reddit.com", "np.reddit.com", "m.reddit.com", "sh.reddit.com", "es.reddit.com",
        "embed.reddit.com", "api.reddit.com", "oauth.reddit.com", "gateway.reddit.com", "WWW.Reddit.COM", "www.reddit.com.", "www.reddit.com:443",
        "www.%72eddit.com", "ｗｗｗ.ｒｅｄｄｉｔ.ｃｏｍ")),
    f"http://www.reddit.com{POST_PATH}", f"www.reddit.com{POST_PATH}", f"  https://www.reddit.com{POST_PATH}  ",
    "https://www.reddit.com/", "https://www.reddit.com/r/boats/", "https://www.reddit.com/r/boats/.rss", "https://www.reddit.com/r/boats/s/AbCd",
    f"https://www.reddit.com{POST_PATH}.json", "https://www.reddit.com/user/ana/", "https://www.reddit.com/search?q=boats", "https://www.reddit.com/robots.txt",
    "https://redd.it/abc123", "https://i.redd.it/a.png", "https://v.redd.it/abc", "https://preview.redd.it/a.png?width=640",
    "https://www.redditmedia.com/r/boats/comments/abc123/", "https://www.redditstatic.com/a.js",
]


LINKS = [u for u in ADDRESSES if u.startswith("http") and u.isascii()]        # as a result or a redirect can carry them


def on_reddit(url):
    host = httpx.URL(url).host.rstrip(".").lower()
    return any(host == d or host.endswith("." + d) for d in ("reddit.com", "redd.it", "redditmedia.com", "redditstatic.com"))


class Off(Base):
    """As it comes: `reddit` is not passed, so these also fail if the default changes."""

    def site(self, answer=lambda q: reply(PAGE), **k):
        self.asked = []

        def record(q):
            self.asked.append(str(q.url))
            return answer(q)
        return self.reader(record, **k)

    async def test_no_address_of_reddit_is_requested(self):
        for archive in (False, True):       # nor is it looked up in the Internet Archive
            rd = self.site(archive=archive)
            for u in ADDRESSES:
                for ask in (rd.page(u), rd.page(u, fresh=True), rd.read(u, query="hull")):
                    with self.assertRaisesRegex(r.Failure, "Reddit is switched off.*robots.txt.*nothing was requested.*snippets", msg=u):
                        await ask
            self.assertEqual(self.asked, [])

    async def test_not_even_its_name_is_looked_up_by_the_real_client(self):
        names = []

        async def resolve(host, port):
            names.append(host)
            return []
        http = r.client()
        http._transport._pool._network_backend = r.PublicNetwork(resolve)
        rd = r.Reader(self.cache(), http)
        self.addAsyncCleanup(rd.close)
        for u in ADDRESSES:
            with self.assertRaises(r.Failure, msg=u):
                await rd.page(u)
        self.assertEqual(names, [])
        with self.assertRaises(r.Failure):
            await rd.page("https://example.org/")
        self.assertEqual(names, ["example.org"])        # the recorder does record

    async def test_other_sites_cannot_lead_there(self):
        for u in LINKS:
            rd = self.site(lambda q: reply("", status=302, location="https://second.example/" if q.url.host == "first.example" else u), archive=True)
            with self.assertRaisesRegex(r.Failure, "Reddit is switched off", msg=u):
                await rd.page("https://first.example/")
            self.assertEqual(self.asked, ["https://first.example/", "https://second.example/"], u)

    async def test_the_last_gate_holds_if_the_first_is_forgotten(self):
        rd = self.site()
        for u in ("https://www.reddit.com/", s.route(LINK).address, r.REDDIT_ROBOTS, "https://i.redd.it/a.png"):
            with self.assertRaisesRegex(r.Failure, "Reddit is switched off", msg=u):
                await rd._attempt(u)
        self.assertEqual(self.asked, [])

    async def test_a_search_keeps_its_snippets_and_reads_other_pages(self):
        rd = self.site()
        await rd.workers.warm()
        results = [{"url": u, "title": "t", "content": "a snippet"} for u in LINKS] + [{"url": "https://example.org/perceptron", "content": "c"}]
        info = await rd.add_passages("perceptron rosenblatt", results)
        self.assertEqual(self.asked, ["https://example.org/perceptron"])
        self.assertEqual((info["read"], info["failed"]), (1, 0))
        self.assertEqual(len(results), len(LINKS) + 1)
        self.assertTrue(all(x["content"] == "a snippet" and "passages" not in x for x in results[:-1]))
        self.assertIn("passages", results[-1])

    def test_only_an_explicit_1_switches_it_on(self):
        for value in (None, "", "0", "true", "1"):
            env = {k: v for k, v in os.environ.items() if k != "REDDIT"} | ({} if value is None else {"REDDIT": value})
            out = subprocess.run([sys.executable, "-c", "from miga import reader; print(reader.REDDIT)"], env=env, capture_output=True, text=True, check=True)
            self.assertEqual(out.stdout.strip(), str(value == "1"), value)


class SwitchedOn(Base):
    """REDDIT=1 is not enough: Reddit has to have changed its mind too."""

    def site(self, robots, answer=lambda q: reply(POST), status=200):
        self.asked = []

        def record(q):
            self.asked.append(str(q.url))
            return reply(robots, status=status, kind="text/plain") if q.url.path == "/robots.txt" else answer(q)
        return self.reader(record, reddit=True)

    async def test_nothing_but_robots_txt_while_programs_are_excluded(self):
        for robots, status in (("User-agent: *\nDisallow: /", 200), ("User-agent: Googlebot\nAllow: /\n\nUser-agent: *\nDisallow: /", 200), ("", 403), ("", 500)):
            rd = self.site(robots, status=status)
            for link in (LINK, LINK.replace("abc123", "other1")):
                with self.assertRaisesRegex(r.Failure, "robots.txt still excludes programs"):
                    await rd.page(link)
            self.assertEqual(self.asked, [r.REDDIT_ROBOTS])     # and only once

    async def test_it_works_again_if_they_are_let_in(self):
        rd = self.site("User-agent: *\nAllow: /")
        self.assertEqual((await rd.page(LINK))["title"], "Leaking hull")
        self.assertEqual(self.asked, [r.REDDIT_ROBOTS, s.route(LINK).address])

    async def test_one_refusal_switches_it_off_for_good(self):
        rd = self.site("User-agent: *\nAllow: /", lambda q: reply("You've been blocked by network security.", status=403))
        rd.turns.clock = lambda: self.now
        self.now = 1000.0
        for _ in range(3):
            with self.assertRaisesRegex(r.Failure, "Reddit refused this reader.*403.*switched off until somebody restarts"):
                await rd.page(LINK)
            self.now += 30 * 24 * 3600
        self.assertEqual(self.asked, [r.REDDIT_ROBOTS, s.route(LINK).address])

    async def test_only_the_embed_pages_are_asked(self):
        rd = self.site("User-agent: *\nAllow: /", lambda q: reply("", status=302, location="https://i.redd.it/a.png"))
        for u in ("https://example.org/", LINK):
            with self.assertRaisesRegex(r.Failure, "leads to Reddit"):
                await rd.page(u)
        self.assertFalse([u for u in self.asked if on_reddit(u) and "embed.reddit.com" not in u])


if __name__ == "__main__":
    unittest.main()
