import json
import unittest
import urllib.parse
from unittest import mock

from miga import reader as r
from miga import social as s
from tests.test_reader import PAGE, Base, reply

LINK = "https://www.reddit.com/r/boats/comments/abc123/leaking_hull/"
POST_ON_X = "https://x.com/jack/status/20"
USER = '<a data-testid="user-name" href="https://www.reddit.com/user/{0}/?utm=x"> {0} </a>'


def page(inside, data=None):
    data = f"<shreddit-screenview-data data='{json.dumps(data)}'></shreddit-screenview-data>" if data else ""
    return f"<html><head><title>Reddit</title></head><body><shreddit-app>{data}{inside}</shreddit-app></body></html>"


POST = page(f"""<div id="embed-container"><a href="https://www.reddit.com/r/boats/?utm=x">boats</a>
<a href="https://www.reddit.com/user/marlow/?utm=x">marlow</a><faceplate-timeago ts="2025-03-04T10:00:00+0000"></faceplate-timeago>
<a id="embed-title" href="{LINK}"><shreddit-embed-title>Leaking hull</shreddit-embed-title></a>
<div id="t3_abc123-post-rtjson-content"><p>It leaks below the <strong>waterline</strong>.</p><ul><li><p>Wood</p></li><li><p>From 1962</p></li></ul>
<blockquote><p>Try epoxy</p></blockquote><p>See <a href="https://example.org/guide">this guide</a></p><pre>a = 1
b = 2</pre></div><a data-testid="upvote"><faceplate-number number="1234"></faceplate-number> upvotes</a><a>View 1,057 comments</a></div>""")
COMMENT = page(f"""<div id="embed-container">{USER.format('tess_k')} commented on <a href="{LINK}">post</a>
<div id="t1_zz9-post-rtjson-content"><p>Open the vent two turns.</p></div>
<a data-testid="upvote"><faceplate-number number="-3"></faceplate-number></a><a>View 12 comments</a></div>""",
               {"comment": {"id": "t1_zz9", "created_timestamp": 1510513883914}})
IMAGE = page(f"""<div id="embed-container">{USER.format('ana')}<shreddit-embed-title>My boat</shreddit-embed-title>
<a href="https://www.reddit.com/x"><img src="https://preview.redd.it/a.png?width=320"><img src="https://preview.redd.it/a.png?width=640"></a></div>""")


def entry(n, text, promoted=False):
    return f"""<div id="embed-feed-post-t3_{n}" data-postdata='{json.dumps({"promoted": promoted})}'>{USER.format('u' + n)}
<a data-testid="post-title" href="https://www.reddit.com/r/boats/comments/{n}/t/?utm=x"> Title {n} </a><div id="t3_{n}-post-rtjson-content"><p>{text}</p></div></div>"""


COMMUNITY = page(entry("a1", "Short.") + entry("ad", "Buy now", True) + entry("b2", "word " * 400))
MISSING = page("<div><div>Not supported post</div></div>")
TWEET = json.dumps({"url": "https://x.com/jack/status/20", "author_name": "jack", "author_url": "https://x.com/jack", "html":
                    '<blockquote class="twitter-tweet"><p>just setting up<br>my twttr</p>&mdash; jack (@jack) <a href="https://x.com/jack/status/20">March 21, 2006</a></blockquote>\n'})


class Routes(unittest.TestCase):
    def test_every_way_of_writing_a_post_is_the_same_post(self):
        for u in ("https://www.reddit.com/r/boats/comments/abc123/leaking_hull/?utm_source=share", "http://old.reddit.com/r/boats/comments/abc123",
                  "https://embed.reddit.com/r/boats/comments/abc123/x"):
            self.assertEqual(s.route(u)[1:], ("https://embed.reddit.com/r/boats/comments/abc123/", "https://www.reddit.com/r/boats/comments/abc123/"), u)
        for u in ("https://www.reddit.com/r/boats/comments/abc123/leaking_hull/zz9/?context=3", "https://www.reddit.com/r/boats/comments/abc123/comment/zz9/"):
            self.assertEqual(s.route(u).address, "https://embed.reddit.com/r/boats/comments/abc123/comment/zz9/", u)
        self.assertEqual(s.route("https://www.reddit.com/u/ana/comments/abc/t/").address, "https://embed.reddit.com/user/ana/comments/abc/")
        self.assertEqual(s.route("https://reddit.com/r/boats/new").address, "https://embed.reddit.com/r/boats/")
        for u in ("https://x.com/jack/status/20?s=20", "https://mobile.twitter.com/jack/status/20/photo/1"):
            self.assertEqual(s.route(u).url, "https://x.com/jack/status/20", u)

    def test_other_sites_are_left_alone(self):
        for u in ("https://example.org/r/boats/comments/abc123/x/", "https://notreddit.com/r/boats/", "https://reddit.com.evil.example/r/boats/",
                  "https://netflix.com/jack/status/20", "https://redditinc.com/", "https://i.redd.it.example.org/a"):
            self.assertIsNone(s.route(u), u)

    def test_what_cannot_be_read_says_why_and_what_to_do(self):
        for u in ("https://www.reddit.com/", "https://www.reddit.com/user/ana/", "https://www.reddit.com/search?q=boats", "https://x.com/jack", "https://x.com/search?q=a"):
            with self.assertRaisesRegex(ValueError, "without an account.*search the web", msg=u):
                s.route(u)
        with self.assertRaisesRegex(ValueError, "full address"):
            s.route("https://redd.it/abc123")


class Parsing(unittest.TestCase):
    def read(self, name, body):
        return s.parse(name, body.encode())

    def test_post(self):
        d = self.read("Reddit", POST)
        self.assertEqual(d["title"], "Leaking hull")
        for part in ("u/marlow · 2025-03-04 · 1,234 upvotes · r/boats · 1,057 comments", "It leaks below the waterline.", "- Wood\n\n- From 1962",
                     "> Try epoxy", "this guide (https://example.org/guide)", "```\na = 1\nb = 2\n```"):
            self.assertIn(part, d["text"])
        self.assertIn("its 1,057 comments are not included", d["doubt"])

    def test_comment(self):
        d = self.read("Reddit", COMMENT)
        self.assertIn("u/tess_k · -3 upvotes · 2017-11-12 · r/boats · 12 replies", d["text"])
        self.assertIn("Open the vent two turns.", d["text"])
        self.assertIn("12 replies are not included", d["doubt"])

    def test_images_are_counted_once(self):
        self.assertIn("[1 image, not shown here]", self.read("Reddit", IMAGE)["text"])

    def test_community(self):
        d = self.read("Reddit", COMMUNITY)
        self.assertEqual(d["title"], "r/boats on Reddit")
        self.assertIn("## Title a1\n\nu/ua1 · https://www.reddit.com/r/boats/comments/a1/t/\n\nShort.", d["text"])
        self.assertNotIn("Buy now", d["text"])
        self.assertLess(len(d["text"]), 1000)
        self.assertTrue(d["text"].endswith("[...]"))
        self.assertIn("the 2 posts", d["doubt"])

    def test_missing_or_changed_pages_are_failures(self):
        for body, why in ((MISSING, "deleted"), (page("<p>Welcome</p>"), "changed"), (page('<div id="embed-container"></div>'), "changed")):
            with self.assertRaisesRegex(ValueError, why):
                self.read("Reddit", body)
        for body in ("<html>JavaScript is not available</html>", "{}", '{"html": ""}', "[]"):
            with self.assertRaisesRegex(ValueError, "changed", msg=body):
                self.read("X", body)

    def test_x(self):
        d = self.read("X", TWEET)
        self.assertEqual(d["text"], "# jack (@jack) on X\n\nMarch 21, 2006 · https://x.com/jack/status/20\n\njust setting up\nmy twttr")
        self.assertIn("experimental", d["doubt"])


class Turns(Base):
    def setUp(self):
        self.asked, self.now = [], 1000.0
        self.answer = lambda q: reply(POST)

    def site(self, archive=False):
        def answer(q):
            if q.url.path == "/robots.txt":
                return reply("User-agent: *\nAllow: /", kind="text/plain")
            self.asked.append(str(q.url))
            return self.answer(q)
        rd = self.reader(answer, archive=archive, reddit=True)
        rd.turns.clock = lambda: self.now
        return rd

    async def test_a_post_is_read_through_the_embed_page_and_kept(self):
        rd = self.site()
        d = await rd.read("https://old.reddit.com/r/boats/comments/abc123/leaking_hull/?utm=1")
        self.assertEqual(self.asked, ["https://embed.reddit.com/r/boats/comments/abc123/"])
        self.assertEqual((d["url"], d["final_url"]), ("https://www.reddit.com/r/boats/comments/abc123/",) * 2)
        self.assertIn("Partial", d["doubt"])
        self.assertEqual((await rd.read(LINK))["via"], "cache")
        self.assertEqual(len(self.asked), 1)

    async def test_one_request_a_minute_and_the_rest_are_told_when(self):
        rd = self.site()
        await rd.page(LINK)
        with self.assertRaisesRegex(r.Failure, "one request every 60 s.*Next turn in 60 s"):
            await rd.page(LINK.replace("abc123", "other1"))
        self.now += 45
        slept = []

        async def sleep(seconds):
            slept.append(seconds)
        with mock.patch.object(r.asyncio, "sleep", sleep):
            await rd.page(LINK.replace("abc123", "other1"))
        self.assertEqual(slept, [15])
        self.assertEqual(len(self.asked), 2)

    async def test_a_restart_does_not_forget_the_turn(self):
        rd = self.site()
        await rd.page(LINK)
        again = r.Turns(rd.cache, clock=lambda: self.now)
        self.assertEqual(again.wait(s.REDDIT), 60)

    async def test_when_the_site_turns_us_away_it_is_left_alone(self):
        for link, source, status, headers, rest in (
                (LINK, s.REDDIT, 429, {"retry-after": "120"}, 120), (LINK, s.REDDIT, 429, {"x-ratelimit-reset": "300"}, 300),
                (POST_ON_X, s.X, 429, {"retry-after": "soon"}, r.REFUSED_S), (POST_ON_X, s.X, 403, {"x-ratelimit-reset": "168"}, r.REFUSED_S)):
            self.asked, self.answer = [], lambda q: reply("", status=status, **headers)
            rd = self.site()
            with self.assertRaisesRegex(r.Failure, f"is blocking this reader.*{status}.*snippet"):
                await rd.page(link)
            self.assertEqual(rd.turns.wait(source), rest)
            self.now += 61      # its turn would have come, if it had not refused
            with self.assertRaisesRegex(r.Failure, "Next turn"):
                await rd.page(link)
            self.assertEqual(len(self.asked), 1)

    async def test_a_search_uses_a_free_turn_but_never_waits(self):
        self.answer = lambda q: reply(POST if "embed" in str(q.url) else PAGE)
        rd = self.site()
        results = [{"url": LINK}, {"url": LINK.replace("abc123", "other1")}, {"url": POST_ON_X},
                   {"url": "https://www.reddit.com/user/ana/"}, {"url": "https://example.org/perceptron"}]
        await rd.workers.warm()
        info = await rd.add_passages("leaking hull perceptron", results)
        self.assertEqual(sorted(map(urllib.parse.unquote, self.asked)), ["https://embed.reddit.com/r/boats/comments/abc123/", "https://example.org/perceptron"])
        self.assertEqual(info["read"], 2)
        self.assertIn("waterline", results[0]["passages"][0])

    async def test_what_cannot_be_read_never_leaves(self):
        rd = self.site(archive=True)
        with self.assertRaisesRegex(r.Failure, "without an account"):
            await rd.page("https://www.reddit.com/user/ana/")
        self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()
