"""MCP over standard input and output, for programs that can only start a command:

  miga stdio        (with Docker: docker exec -i miga-server-1 .venv/bin/python -m miga stdio)

Every message is handed to the service, so all agents share one cache and one pace. If it is not running, it is started.
"""
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import background, home


def forward(message, url, version):
    """The service's answer to one message, or None when it has none (notifications)."""
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if version:
        headers["MCP-Protocol-Version"] = version
    try:
        with urllib.request.urlopen(urllib.request.Request(url, json.dumps(message).encode(), headers), timeout=180) as r:
            answer = r.read()
    except urllib.error.HTTPError as e:
        answer = e.read()
    except OSError as e:
        answer = json.dumps({"error": {"code": -32000, "message": f"Miga does not answer: {e}"}}).encode()
    if "id" not in message or "method" not in message:
        return None
    try:
        d = json.loads(answer)
        assert isinstance(d, dict) and ("result" in d or "error" in d)
    except (ValueError, AssertionError):
        d = {"error": {"code": -32603, "message": f"unexpected answer: {answer[:200].decode(errors='replace')}"}}
    return {**d, "jsonrpc": "2.0", "id": message["id"]}


def wake():
    """Starts the service if nobody did. Whatever goes wrong is told to the agent when it asks for something."""
    try:
        background.start()
    except (background.Problem, OSError) as e:
        print(f"miga: {e}", file=sys.stderr, flush=True)       # agents keep this in their logs


def main(url=None, lines=None, out=None):
    lines, out = lines or sys.stdin.buffer, out or sys.stdout.buffer
    lock, version = threading.Lock(), None
    if url is None:
        url = f"{home.address()}/mcp"
        if not os.environ.get("SEARXNG_URL"):       # in the container it is always running
            wake()

    def send(d):
        with lock:
            out.write(json.dumps(d, ensure_ascii=False).encode() + b"\n")
            out.flush()

    def answer(message):
        if d := forward(message, url, version):
            send(d)
    with ThreadPoolExecutor(16) as pool:
        for line in lines:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
                assert isinstance(message, dict)
            except (ValueError, AssertionError):
                send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "not a JSON-RPC message"}})
                continue
            if message.get("method") == "initialize":       # the rest has to name the version agreed here
                if d := forward(message, url, None):
                    version = (d.get("result") or {}).get("protocolVersion")
                    send(d)
            else:
                pool.submit(answer, message)
