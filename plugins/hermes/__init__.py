"""search-stack as a Hermes web backend: serves both web_search and web_extract from your own machine.

Env (optional):
  SEARCH_STACK_URL          default http://127.0.0.1:8890
  SEARCH_STACK_READ_PAGES   0 = snippets only. By default each search also reads the top pages and returns the
                            passages that match: about 2 s more per search, and agents need far fewer searches.
"""
from __future__ import annotations

from typing import Any

import httpx

from agent.web_search_provider import WebSearchProvider, get_provider_env

DEFAULT_URL = "http://127.0.0.1:8890"


def _call(method: str, path: str, timeout: float, **kw: Any) -> dict[str, Any]:
    """JSON reply, or ValueError with a message meant for the agent."""
    base = (get_provider_env("SEARCH_STACK_URL") or DEFAULT_URL).rstrip("/")
    try:
        r = httpx.request(method, base + path, timeout=timeout, trust_env=False, **kw)
    except httpx.HTTPError as exc:
        raise ValueError(f"search-stack is not reachable at {base} ({type(exc).__name__}). Is it running?") from None
    try:
        data = r.json()
    except ValueError:
        raise ValueError(f"search-stack returned HTTP {r.status_code}: {r.text[:200]}") from None
    if r.status_code != 200:
        raise ValueError(data.get("error") or f"search-stack returned HTTP {r.status_code}")
    return data


class SearchStackProvider(WebSearchProvider):
    name = "search-stack"
    display_name = "search-stack (local)"

    def is_available(self) -> bool:
        return True   # installing and enabling the plugin is the opt-in; no network allowed here

    def supports_extract(self) -> bool:
        return True

    def search(self, query: str, limit: int = 5) -> dict[str, Any]:
        try:
            pages = 0 if (get_provider_env("SEARCH_STACK_READ_PAGES") or "1") == "0" else 6
            data = _call("GET", "/search", 60, params={"q": query, "limit": max(1, min(int(limit), 50)), "passages": pages})
        except ValueError as exc:
            return {"success": False, "error": str(exc)}
        note = {"note": data["note"]} if data.get("note") else {}
        return {"success": True, "data": {**note, "web": [
            {"title": r.get("title") or "", "url": r["url"], "position": i,
             "description": "\n".join(filter(None, [r.get("content"), *(r.get("passages") or []), r.get("note") and f"[{r['note']}]"]))}
            for i, r in enumerate(data["results"], 1)
        ]}}

    def extract(self, urls: list[str], **kwargs: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for i in range(0, len(urls), 10):
            batch = list(urls[i:i + 10])
            try:
                # Whole pages: Hermes does its own windowing and keeps the full text on disk.
                results = _call("POST", "/read", 90, json={"urls": batch, "max_chars": 500_000})["results"]
            except ValueError as exc:
                results = [{"error": str(exc)} for _ in batch]
            for url, r in zip(batch, results):
                if r.get("error"):
                    out.append({"url": url, "title": "", "content": "", "error": r["error"]})
                    continue
                text = r["content"]
                if r.get("via") == "archive" or r.get("archived"):
                    text = f"[Archived copy from {r.get('archived') or 'unknown date'}; live page: {r.get('live_error')}]\n\n{text}"
                if r.get("doubt"):
                    text = f"[{r['doubt']}]\n\n{text}"
                out.append({"url": url, "title": r.get("title") or "", "content": text, "raw_content": text,
                            "metadata": {"sourceURL": r.get("final_url") or url, "title": r.get("title") or ""}})
        return out

    def get_setup_schema(self) -> dict[str, Any]:
        return {"name": "search-stack", "badge": "free · local", "tag": "Search and page reading on your own machine, no API keys.",
                "env_vars": [{"key": "SEARCH_STACK_URL", "prompt": f"search-stack URL (blank for {DEFAULT_URL})",
                              "url": "", "optional": True}]}


def register(ctx) -> None:
    ctx.register_web_search_provider(SearchStackProvider())
