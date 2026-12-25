"""MCP (https://modelcontextprotocol.io) with what this service needs of it: some tools, one answer in JSON for each request, and nothing kept from one to the next.

Its official library does this too, and a lot that has no use here: loading it was half of the memory of the service at rest, and two thirds of the processor that
starting takes. The tests come in through the client of that library, so that both understand each other.

There are two ways of speaking, and agents of both. Up to 2025-11-25, a conversation starts with a greeting: `initialize`. Since 2026-07-28 it does not: each request
says in its `_meta` the version it speaks and what the client can do, and repeats in its headers what a proxy may want to know without reading the body.
"""
import base64
import inspect
import json
import logging

from starlette.requests import ClientDisconnect, Request
from starlette.responses import PlainTextResponse, Response

GREETING = "2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"
VERSION, META = "2026-07-28", "io.modelcontextprotocol/"
NOT_JSON, NOT_A_MESSAGE, NO_SUCH_METHOD, BAD_PARAMS, HEADERS_DIFFER, NO_SUCH_VERSION = -32700, -32600, -32601, -32602, -32020, -32022
LARGEST = 4 << 20
LISTS = {"tools/list": "tools", "resources/list": "resources", "resources/templates/list": "resourceTemplates", "prompts/list": "prompts"}
CAN = {"prompts": {"listChanged": False}, "resources": {"listChanged": False, "subscribe": False}, "tools": {"listChanged": False}}
NEEDS = {"initialize": {"protocolVersion": str, "capabilities": dict, "clientInfo": dict}, "tools/call": {"name": str}, "prompts/get": {"name": str}, "resources/read": {"uri": str}}
NAMED = {"tools/call": "name", "prompts/get": "name", "resources/read": "uri"}      # what also goes in the header mcp-name
YES, NO = {"true", "1", "1.0", "yes", "y", "on", "t"}, {"false", "0", "0.0", "no", "n", "off", "f"}


class ToolError(Exception):
    """What it says is for the agent."""


class Refused(Exception):
    def __init__(self, status, code, message, **data):
        self.status, self.error = status, {"code": code, "message": message, **data}


class MCP:
    def __init__(self, name, version, instructions):
        self.me, self.instructions, self.tools, self.described = {"name": name, "version": version}, instructions, {}, []

    def tool(self, fn):
        """Its description is what the agent reads, and the annotation of each parameter is JSON Schema. One that is None by default may be left out or be null; the
        agent is only told the first: saying the other too takes twice the words."""
        takes = {n: (p.annotation, p.default) for n, p in inspect.signature(fn).parameters.items()}
        self.tools[fn.__name__] = fn, takes
        self.described.append({"name": fn.__name__, "description": fn.__doc__, "annotations": {"readOnlyHint": True, "openWorldHint": True}, "inputSchema": {
            "type": "object", "properties": {n: s if d in (None, inspect.Parameter.empty) else {**s, "default": d} for n, (s, d) in takes.items()},
            "required": [n for n, (_, d) in takes.items() if d is inspect.Parameter.empty]}})
        return fn

    async def __call__(self, scope, receive, send):
        await (await self._respond(Request(scope, receive)))(scope, receive, send)

    async def _respond(self, request):
        id = None
        try:
            if request.method != "POST":
                raise Refused(405, NOT_A_MESSAGE, "Method Not Allowed")
            if not request.headers.get("content-type", "").lower().startswith("application/json"):      # what a web page can send without asking is none of this
                return PlainTextResponse("Invalid Content-Type header", 400)
            if not {"application/json", "application/*", "*/*"} & {a.split(";")[0].strip().lower() for a in request.headers.get("accept", "").split(",")}:
                raise Refused(406, NOT_A_MESSAGE, "Not Acceptable: Client must accept application/json")
            body = bytearray()
            async for part in request.stream():
                body += part
                if len(body) > LARGEST:
                    return PlainTextResponse("Request body too large", 413)
            try:
                message = json.loads(body)
            except (ValueError, RecursionError):
                raise Refused(400, NOT_JSON, "Parse error") from None
            greeted = request.headers.get("mcp-protocol-version", GREETING[0]) in GREETING
            kind = _kind(message)
            if isinstance(message, dict) and "method" in message and type(message.get("id")) in (int, str):
                id = message["id"]          # as soon as it is known, so that whoever gets a refusal knows of what
            if not kind or kind == "answer" and not greeted:
                raise Refused(400, NOT_A_MESSAGE, "Body must be a single JSON-RPC message")
            if kind != "request":
                if not greeted:
                    _check_version(request.headers["mcp-protocol-version"])
                return Response(status_code=202)
            method, params = message["method"], message.get("params") or {}
            if not greeted:
                _check_envelope(request.headers, method, params)
            result = await self._result(method, params, greeted)
            if not greeted:
                result |= {"resultType": "complete", "_meta": {META + "serverInfo": self.me}}
            return _json({"jsonrpc": "2.0", "id": id, "result": result})
        except Refused as e:
            return _json({"jsonrpc": "2.0", "id": id, "error": e.error}, e.status, {"allow": "POST"} if e.status == 405 else None)
        except ClientDisconnect:
            return Response(status_code=400)        # nobody receives it

    async def _result(self, method, params, greeted):
        if not all(isinstance(params.get(name), kind) for name, kind in NEEDS.get(method, {}).items()):
            raise _bad_params()
        if greeted and method == "initialize":
            asked = params["protocolVersion"]
            return {"protocolVersion": asked if asked in GREETING else GREETING[-1], "capabilities": CAN, "serverInfo": self.me, "instructions": self.instructions}
        if greeted and method == "ping":
            return {}
        fresh = {} if greeted else {"ttlMs": 0, "cacheScope": "private"}
        if not greeted and method == "server/discover":
            return {"supportedVersions": [VERSION], "capabilities": CAN, "instructions": self.instructions, **fresh}
        if method in LISTS:
            return {LISTS[method]: self.described if method == "tools/list" else [], **fresh}
        if method == "tools/call":
            return await self._call(params["name"], params.get("arguments"))
        if method == "prompts/get":
            raise Refused(200, BAD_PARAMS, f"Unknown prompt: {params['name']}")
        if method == "resources/read":
            raise Refused(200, BAD_PARAMS, f"Unknown resource: {params['uri']}", data={"uri": params["uri"]})
        raise Refused(200 if greeted else 404, NO_SUCH_METHOD, "Method not found", data=method)

    async def _call(self, name, given):
        if not isinstance(given := {} if given is None else given, dict):
            raise _bad_params()
        failed = True
        if name not in self.tools:
            text = f"Unknown tool: {name}"
        else:
            fn, takes = self.tools[name]
            try:
                text, failed = await fn(**_arguments(takes, given)), False
            except ToolError as e:
                text = f"Error executing tool {name}: {e}"
            except Exception:
                logging.getLogger(__name__).exception("%s failed", name)
                text = f"Error executing tool {name}"
        return {"content": [{"type": "text", "text": text}], "isError": failed}


def _json(d, status=200, headers=None):
    # JSON can bring half a character, which cannot be written.
    return Response(json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode(errors="replace"), status, headers, "application/json")


def _bad_params(status=200):
    return Refused(status, BAD_PARAMS, "Invalid request parameters", data="")


def _kind(m):
    if not isinstance(m, dict) or m.get("jsonrpc") != "2.0":
        return None
    if "method" not in m:
        return "answer" if "result" in m or "error" in m else None
    if not isinstance(m["method"], str) or not isinstance(m.get("params", {}), dict | None):
        return None
    if type(m.get("id")) in (int, str):
        return "request"
    # Some write a null where there should be no id.
    return "notification" if "id" not in m or m["id"] is None and m["method"].startswith("notifications/") else None


def _check_version(version):
    if version != VERSION:
        raise Refused(400, NO_SUCH_VERSION, "Unsupported protocol version", data={"supported": [VERSION], "requested": version})


def _check_envelope(headers, method, params):
    """A client that contradicts itself is told so before anything else: what a proxy let through because of the headers has to be what is done."""
    for name in ("mcp-protocol-version", "mcp-method", "mcp-name"):
        if len(headers.getlist(name)) > 1:
            raise Refused(400, HEADERS_DIFFER, f"{name} header appears more than once")
    version, can, who = (META + k for k in ("protocolVersion", "clientCapabilities", "clientInfo"))
    meta = params.get("_meta")
    if not isinstance(meta, dict):
        raise Refused(400, BAD_PARAMS, f"params._meta must be an object carrying the required '{version}' and '{can}' envelope keys")
    if missing := [k for k in (version, can) if k not in meta]:
        raise Refused(400, BAD_PARAMS, f"params._meta is missing the required envelope key(s): {', '.join(missing)}")
    if headers["mcp-protocol-version"] != meta[version]:
        raise Refused(400, HEADERS_DIFFER, "mcp-protocol-version header does not match the request envelope's protocol version")
    if headers.get("mcp-method") != method:
        raise Refused(400, HEADERS_DIFFER, "mcp-method header does not match the request body's method")
    if (name := NAMED.get(method)) and params.get(name) is not None and _plain(headers.get("mcp-name")) != params[name]:
        raise Refused(400, HEADERS_DIFFER, f"mcp-name header does not match the request body's '{name}' parameter")
    _check_version(meta[version])
    client = meta.get(who) or {"name": "", "version": ""}
    if not isinstance(meta[can], dict) or not isinstance(client, dict) or not all(isinstance(client.get(k), str) for k in ("name", "version")):
        raise _bad_params(400)


def _plain(header):
    """A name that does not fit in a header comes in base64."""
    if header and header.startswith("=?base64?") and header.endswith("?="):
        try:
            return base64.b64decode(header[9:-2], validate=True).decode()
        except ValueError:
            return None
    return header


def _arguments(takes, given):
    """Models get the types wrong often, and a "5" can only mean one thing. Everything that is wrong is said at once, so that they do not need one more try for each."""
    args, wrong = {}, []
    for name, (schema, default) in takes.items():
        if name not in given:
            if default is inspect.Parameter.empty:
                wrong.append(f"{name} is required")
        elif default is not None or given[name] not in (None, "null"):
            try:
                args[name] = _value(schema, given[name])
            except (TypeError, ValueError, OverflowError):
                wrong.append(f"{name} must be {_wanted(schema)}")
    if wrong:
        raise ToolError("; ".join(wrong))
    return args


def _value(schema, value):
    if schema["type"] == "string" and isinstance(value, str):
        value.encode()          # half a character, see `_json`: neither can it be searched
    elif schema["type"] == "integer" and float(value) == int(float(value)):
        value = int(float(value))
    elif schema["type"] == "boolean" and isinstance(value, str | int | float) and (word := str(value).lower()) in YES | NO:     # writing down a list could take a minute
        value = word in YES
    else:
        raise ValueError
    if value not in schema.get("enum", [value]) or not schema.get("minimum", value) <= value <= schema.get("maximum", value):
        raise ValueError
    return value


def _wanted(schema):
    if "enum" in schema:
        return f"one of {', '.join(schema['enum'])}"
    limits = "".join(f" {words} {schema[k]:,}" for k, words in (("minimum", "from"), ("maximum", "to")) if k in schema)
    return {"string": "text", "integer": "an integer", "boolean": "true or false"}[schema["type"]] + limits
