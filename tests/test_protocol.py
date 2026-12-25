import json
import logging
import time
import unittest

import httpx

from miga.protocol import GREETING, META, VERSION, MCP, ToolError

m = MCP("t", "1", "Hello.")


@m.tool
async def add(a: {"type": "integer", "minimum": 1}, b: {"type": "integer"} = 2, twice: {"type": "boolean"} = False, unit: {"type": "string", "enum": ["m", "km"]} = None):
    """Adds."""
    if a == 13:
        raise ToolError("not that one")
    if a == 14:
        raise RuntimeError("a secret of the code")
    return f"{(a + b) * (1 + twice)} {unit}"


def envelope(version=VERSION, **more):
    return {META + "protocolVersion": version, META + "clientCapabilities": {}, **more}


class Protocol(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(m), base_url="http://t", headers={"accept": "application/json"})

    async def ask(self, method, params=None, headers={}, **more):
        body = json.dumps({"jsonrpc": "2.0", "id": 7, "method": method, "params": params, **more})
        r = await self.http.post("/mcp", content=body, headers={"content-type": "application/json", **headers})
        return r.status_code, r.json() if r.content else None

    async def new(self, method, params={}, headers={}, meta=envelope()):
        """Without a greeting."""
        named = {"mcp-name": params["name"]} if "name" in params else {}
        return await self.ask(method, {**params, "_meta": meta}, {"mcp-protocol-version": VERSION, "mcp-method": method, **named, **headers})

    async def test_greeting(self):
        for asked, agreed in (*((v, v) for v in GREETING), (VERSION, GREETING[-1]), ("1999-01-01", GREETING[-1])):
            status, d = await self.ask("initialize", {"protocolVersion": asked, "capabilities": {}, "clientInfo": {}})
            self.assertEqual((status, d["id"], d["result"]["protocolVersion"], d["result"]["serverInfo"]["name"]), (200, 7, agreed, "t"))

    async def test_both_ways_get_the_same(self):
        for method, params, key in (("tools/list", {}, "tools"), ("prompts/list", {}, "prompts"), ("tools/call", {"name": "add", "arguments": {"a": 1}}, "content")):
            old, new = (await self.ask(method, params))[1]["result"], (await self.new(method, params))[1]["result"]
            self.assertEqual(old[key], new[key])
            self.assertEqual((new["resultType"], new["_meta"]), ("complete", {META + "serverInfo": m.me}))
        self.assertEqual((await self.new("server/discover", meta=envelope(**{META + "clientInfo": None})))[1]["result"]["supportedVersions"], [VERSION])

    async def test_how_a_tool_is_described(self):
        [tool] = (await self.ask("tools/list"))[1]["result"]["tools"]
        self.assertEqual(tool["inputSchema"], {"type": "object", "required": ["a"], "properties": {
            "a": {"type": "integer", "minimum": 1}, "b": {"type": "integer", "default": 2}, "twice": {"type": "boolean", "default": False}, "unit": {"type": "string", "enum": ["m", "km"]}}})

    async def test_what_a_tool_is_given(self):
        for given, says, failed in (({"a": 1}, "3 None", False), ({"a": "1", "b": 3.0, "twice": "True", "unit": None}, "8 None", False), ({"a": 1, "unit": "km", "other": 1}, "3 km", False), ({"a": 1, "unit": "null", "twice": 0.0}, "3 None", False),
                                    ({"b": None, "twice": 2, "unit": "mile"}, "Error executing tool add: a is required; b must be an integer; twice must be true or false; unit must be one of m, km", True),
                                    ({"a": 0}, "Error executing tool add: a must be an integer from 1", True), ({"a": [1]}, "Error executing tool add: a must be an integer from 1", True),
                                    ({"a": 1.5}, "Error executing tool add: a must be an integer from 1", True), ({"a": "1e999"}, "Error executing tool add: a must be an integer from 1", True),
                                    ({"a": 1, "unit": "\ud800"}, "Error executing tool add: unit must be one of m, km", True), ({"a": 13}, "Error executing tool add: not that one", True)):
            d = (await self.ask("tools/call", {"name": "add", "arguments": given}))[1]["result"]
            self.assertEqual((d["content"], d["isError"]), ([{"type": "text", "text": says}], failed), given)
        self.assertEqual((await self.ask("tools/call", {"name": "x\ud800"}))[1]["result"]["content"][0]["text"], "Unknown tool: x?")

    async def test_a_list_made_to_be_slow_is_not(self):
        t, slow = time.process_time(), "[" * 3000 + "[1]," * 300_000 + "1" + "]" * 3000
        r = await self.http.post("/mcp", headers={"content-type": "application/json"}, content=
                                 '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"add","arguments":{"a":1,"twice":' + slow + "}}}")
        self.assertIn("twice must be true or false", r.text)
        self.assertLess(time.process_time() - t, 1)

    async def test_what_broke_is_written_down_and_not_told(self):
        with self.assertLogs("miga.protocol", logging.ERROR) as log:
            d = (await self.ask("tools/call", {"name": "add", "arguments": {"a": 14}}))[1]["result"]
        self.assertEqual((d["content"][0]["text"], d["isError"]), ("Error executing tool add", True))
        self.assertIn("a secret of the code", log.output[0])

    async def test_what_is_refused(self):
        for status, code, got in (
                (200, -32602, await self.ask("initialize", {"protocolVersion": 1})), (200, -32602, await self.ask("tools/call")), (200, -32602, await self.ask("tools/call", {"name": "add", "arguments": [1]})),
                (200, -32601, await self.ask("nothing")), (200, -32601, await self.ask("server/discover")), (404, -32601, await self.new("nothing")), (404, -32601, await self.new("ping")),
                (400, -32600, await self.ask("ping", [1])), (400, -32600, await self.ask("ping", id=None)), (400, -32600, await self.ask("ping", id=True)), (400, -32600, await self.ask("ping", jsonrpc="1.0")),
                (400, -32602, await self.new("tools/list", meta=None)), (400, -32602, await self.new("tools/list", meta={})), (400, -32602, await self.new("tools/list", meta=envelope(**{META + "clientInfo": 1}))),
                (400, -32020, await self.new("tools/list", headers={"mcp-method": "ping"})), (400, -32020, await self.new("tools/list", meta=envelope("2027-01-01"))),
                (400, -32020, await self.new("tools/call", {"name": "add"}, {"mcp-name": "other"})), (400, -32020, await self.new("tools/call", {"name": "add"}, {"mcp-name": "=?base64?b3RoZXI=?="})),
                (400, -32022, await self.new("tools/list", headers={"mcp-protocol-version": "2027-01-01"}, meta=envelope("2027-01-01")))):
            self.assertEqual((got[0], got[1]["error"]["code"]), (status, code), got)
        self.assertEqual((await self.new("tools/call", {"name": "add"}, {"mcp-name": "=?base64?YWRk?="}))[0], 200)

    async def test_what_does_not_arrive_as_it_should(self):
        good = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"})
        for status, body, headers in ((200, good, {}), (200, good, {"accept": "*/*"}), (406, good, {"accept": "text/event-stream"}), (400, good, {"content-type": "text/plain"}), (400, "{", {}), (400, "[" * 100_000, {}),
                                      (400, f"[{good}]", {}), (413, good + " " * (4 << 20), {}), (202, '{"jsonrpc": "2.0", "method": "notifications/initialized"}', {}),
                                      (202, '{"jsonrpc": "2.0", "id": null, "method": "notifications/initialized"}', {}), (202, '{"jsonrpc": "2.0", "id": 1, "result": {}}', {})):
            r = await self.http.post("/mcp", content=body, headers={"content-type": "application/json", **headers})
            self.assertEqual(r.status_code, status, (body[:80], headers))
        r = await self.http.get("/mcp")
        self.assertEqual((r.status_code, r.headers["allow"]), (405, "POST"))


if __name__ == "__main__":
    unittest.main()
