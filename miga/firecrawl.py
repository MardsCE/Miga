"""The two calls of the Firecrawl API that agents use, so that programs written for it only need another address.

POST /v1/scrape, /v2/scrape   {"url"}            one page as Markdown
POST /v1/search, /v2/search   {"query","limit"}  web results, with what the first pages say about the query in `description`;
                                                 with scrapeOptions, the whole text of every page instead

The key they send is ignored. Anything the reader doubts goes at the top of the text: most of these clients drop `warning`.
"""
import asyncio

from starlette.responses import JSONResponse
from starlette.routing import Route

from .reader import Failure, NotAllowed, caveats, in_content
from .search import BadRequest, outage

WHOLE_PAGE = 500_000
RECENT = {"qdr:d": "day", "qdr:w": "week", "qdr:m": "month", "qdr:y": "year"}


def _error(message, status):
    # Never 502: the official client takes it for a passing fault and asks again.
    return JSONResponse({"success": False, "error": message}, status)


def _wants_markdown(options):
    formats = options.get("formats") or ["markdown"]
    if not isinstance(formats, list):
        raise BadRequest("formats must be a list")
    return "markdown" in [f.get("type") if isinstance(f, dict) else f for f in formats]


def _document(url, d):
    notes = caveats(d)
    text = "\n".join(f"> [{n}]" for n in notes) + "\n\n" + d["content"] if notes else d["content"]
    meta = {"title": d["title"], "sourceURL": url, "url": d["final_url"], "statusCode": 200}
    return {"markdown": text, "metadata": meta, **({"warning": " ".join(notes)} if notes else {})}


def routes(service, pages):
    async def body(request):
        try:
            p = await request.json()
        except ValueError:
            p = None
        if not isinstance(p, dict):
            raise BadRequest("expected a JSON object")
        return p

    async def scrape(request):
        try:
            p = await body(request)
            url = p.get("url")
            if not isinstance(url, str) or not url.strip():
                raise BadRequest("url is required")
            if not _wants_markdown(p):
                raise BadRequest("only the markdown format is supported")
            d = await service.reader.read(url.strip(), max_chars=WHOLE_PAGE, fresh=p.get("maxAge") == 0)
        except BadRequest as e:
            return _error(str(e), 400)
        except Failure as e:
            return _error(f"Could not read the page: {e}", 403 if isinstance(e, NotAllowed) else 500)
        return JSONResponse({"success": True, "data": _document(url, d)})

    async def search(request):
        try:
            p = await body(request)
            options = p.get("scrapeOptions") or {}
            read = bool(options.get("formats")) and _wants_markdown(options)
            d = await service.search({"q": p.get("query") or "", "limit": min(int(p.get("limit") or 5), 10 if read else 50),
                                      "passages": 0 if read else pages, "language": p.get("lang") or "", "time_range": RECENT.get(p.get("tbs"), "")})
        except (BadRequest, AttributeError, TypeError, ValueError) as e:
            return _error(str(e), 400)
        if reason := outage(d):
            return _error(f"search unavailable: {reason}", 503)
        if not read:
            in_content(d)

        async def row(i, r):
            out = {"url": r["url"], "title": r.get("title") or "", "description": r.get("content") or "", "position": i}
            if read:
                try:
                    out |= _document(r["url"], await service.reader.read(r["url"], max_chars=WHOLE_PAGE))
                except Failure as e:
                    out |= {"metadata": {"sourceURL": r["url"], "url": r["url"], "title": out["title"], "error": str(e)}}
            return out
        rows = await asyncio.gather(*(row(i, r) for i, r in enumerate(d["results"], 1)))
        data = rows if request.url.path.startswith("/v1") else {"web": rows}
        return JSONResponse({"success": True, "data": data, **({"warning": d["note"]} if d.get("note") else {})})

    return [Route(f"/{v}/{name}", f, methods=["POST"]) for v in ("v1", "v2") for name, f in (("scrape", scrape), ("search", search))]
