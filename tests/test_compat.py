"""Programs written for something else: Firecrawl's API, and MCP by command."""
import asyncio
import io
import json

from miga import stdio
from miga.extract import PREVIEW
from miga.reader import MENUS
from tests.test_reader import PAGE
from tests.test_server import Base, blocked, fine

APP = "<html><body><a>Home</a><a>Shop</a><a>About our company</a>" + "<a>Another menu entry</a>" * 6 + "<script src=/a.js></script>" * 6
PREVIEWED = PAGE.replace("</article>", "<p>Subscribe to continue reading</p></article>")
LOGIN = "<html><title>Log in</title><body><form>Log in to continue<input name=user><input type=password></form></body></html>"


class Firecrawl(Base):
    async def post(self, path, **body):
        r = await self.http.post(path, json=body, headers={"authorization": "Bearer anything"})
        return r.status_code, r.json()

    async def test_scrape(self):
        await self.start(fine)
        for v in ("v1", "v2"):
            for formats in ({}, {"formats": ["markdown", "html"]}, {"formats": [{"type": "markdown"}]}):
                status, d = await self.post(f"/{v}/scrape", url="https://x.test/", onlyMainContent=True, **formats)
                self.assertEqual((status, d["success"]), (200, True))
                self.assertIn("Rosenblatt", d["data"]["markdown"])
                self.assertEqual(d["data"]["metadata"]["sourceURL"], "https://x.test/")
                self.assertNotIn("warning", d["data"])

    async def test_scrape_fails_out_loud(self):
        await self.start(fine, page=LOGIN)
        status, d = await self.post("/v2/scrape", url="https://x.test/")
        self.assertEqual((status, d["success"]), (500, False))
        self.assertIn("Could not read the page", d["error"])
        for wrong, code in (({"url": "file:///etc/passwd"}, 403), ({}, 400), ({"url": 3}, 400), ({"url": "https://x.test/", "formats": ["screenshot"]}, 400),
                            ({"url": "https://x.test/", "formats": "markdown"}, 400), ({"url": "https://www.reddit.com/r/x/"}, 500)):
            status, d = await self.post("/v1/scrape", **wrong)
            self.assertEqual((status, d["success"]), (code, False), wrong)
        self.assertEqual((await self.http.post("/v2/scrape", content="[1]")).status_code, 400)
        self.assertEqual((await self.http.post("/v2/scrape", content="{")).status_code, 400)

    async def test_a_doubt_is_in_the_text_itself(self):
        await self.start(fine, page=APP)
        _, d = await self.post("/v2/scrape", url="https://x.test/")
        self.assertTrue(d["data"]["markdown"].startswith(f"> [{MENUS}]\n\n"), d)
        self.assertEqual(d["data"]["warning"], MENUS)

    async def test_search(self):
        await self.start(fine)
        _, d = await self.post("/v2/search", query="perceptron", limit=3, sources=["web"])
        self.assertEqual([r["position"] for r in d["data"]["web"]], [1, 2, 3])
        # Most of these programs hand the agent the description and nothing else.
        self.assertIn("Rosenblatt", " ".join(r["description"] for r in d["data"]["web"]))
        self.assertNotIn("markdown", d["data"]["web"][0])
        _, d = await self.post("/v1/search", query="perceptron", limit=2, tbs="qdr:w", scrapeOptions={"formats": ["markdown"]})
        self.assertEqual(len(d["data"]), 2)
        self.assertIn("Rosenblatt", d["data"][0]["markdown"])
        self.assertEqual(d["data"][0]["description"], "snippet")        # it already gets the whole page
        for wrong in ({}, {"query": "x", "limit": "z"}, {"query": "x", "scrapeOptions": 3}):
            status, d = await self.post("/v2/search", **wrong)
            self.assertEqual((status, d["success"]), (400, False), wrong)

    async def test_outage_is_an_error(self):
        await self.start(blocked)
        status, d = await self.post("/v2/search", query="x")
        self.assertEqual(status, 503)
        self.assertIn("CAPTCHA", d["error"])

    async def test_other_websites_are_turned_away(self):
        await self.start(fine)
        for path in ("/", "/v2/scrape", "/v1/search"):
            r = await self.http.post(path, json={"url": "https://x.test/", "query": "x"}, headers={"origin": "https://evil.test"})
            self.assertEqual(r.status_code, 403, path)

    async def test_home_gives_the_addresses(self):
        await self.start(fine)
        r = await self.http.get("/")
        self.assertIn("can search", r.text)
        self.assertIn(f"{self.url}/mcp", r.text)
        self.assertEqual(len((await self.http.get("/", params={"q": "perceptron", "format": "json"})).json()["results"]), 5)


class Passages(Base):
    """The second address, for programs that only read `content`."""

    async def test_what_the_pages_say_is_in_the_content(self):
        await self.start(fine)
        for path in ("/passages", "/passages/", "/passages/search"):
            d = (await self.http.get(path, params={"q": "perceptron", "format": "json"})).json()
            self.assertEqual(len(d["results"]), 5, path)
            told = [r["content"] for r in d["results"] if "Rosenblatt" in r["content"]]
            self.assertEqual(len(told), 1, path)        # these pages all say the same, and once is enough
            self.assertIn("snippet", told[0])
            self.assertFalse({"passages", "repeated"} & {k for r in d["results"] for k in r})
        # The address everyone already uses stays as it was, also for what is cached.
        d = (await self.http.get("/search", params={"q": "perceptron"})).json()
        self.assertEqual(d["results"][0]["content"], "snippet")
        self.assertNotIn("pages", d)

    async def test_warnings_are_in_the_content(self):
        await self.start(fine, page=PREVIEWED)      # and a single engine answered
        d = (await self.http.get("/passages", params={"q": "perceptron"})).json()
        self.assertTrue(d["note"])
        self.assertTrue(d["results"][0]["content"].startswith(f"[{d['note']}]\n"), d["results"][0])
        self.assertEqual([r["content"].endswith(f"\n[{PREVIEW}]") for r in d["results"] if "Rosenblatt" in r["content"]], [True])
        self.assertNotIn(d["note"], d["results"][1]["content"])

    async def test_outage_and_mistakes(self):
        await self.start(blocked)
        self.assertEqual((await self.http.get("/passages", params={"q": "x"})).status_code, 503)
        self.assertEqual((await self.http.get("/passages")).status_code, 400)
        self.assertEqual((await self.http.get("/passages?q=x", headers={"origin": "https://evil.test"})).status_code, 403)


class Stdio(Base):
    async def talk(self, *messages, url=None):
        out = io.BytesIO()
        lines = [m if isinstance(m, bytes) else json.dumps(m).encode() + b"\n" for m in messages]
        await asyncio.to_thread(stdio.main, url or f"{self.url}/mcp", lines, out)
        return {d["id"]: d for d in map(json.loads, out.getvalue().splitlines())}

    async def test_conversation(self):
        await self.start(fine)
        hello = {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
        got = await self.talk(
            hello, {"jsonrpc": "2.0", "method": "notifications/initialized"}, b"\n", b"nonsense\n",
            {"jsonrpc": "2.0", "id": "a", "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "web_read", "arguments": {"url": "https://x.test/"}}})
        self.assertEqual(set(got), {0, None, "a", 2})
        self.assertEqual(got[0]["result"]["serverInfo"]["name"], "miga")
        self.assertEqual({t["name"] for t in got["a"]["result"]["tools"]}, {"web_search", "web_read"})
        self.assertIn("Rosenblatt", got[2]["result"]["content"][0]["text"])

    async def test_service_down(self):
        got = await self.talk({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, url="http://127.0.0.1:9/mcp")
        self.assertIn("does not answer", got[1]["error"]["message"])
