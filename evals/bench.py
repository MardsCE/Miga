#!/usr/bin/env python3
"""Run the brave-search-evals harness against this stack and its rivals, without modifying the harness clone.

Takes the same arguments as the harness's run.py and adds these --retriever values:
  miga                 this service, snippets only (BASE, by default http://127.0.0.1:8890)
  miga-pages           this service, also reading the first pages and adding the passages that match the query
  searxng              SearXNG as it installs (evals/rivals.sh)
  searxng-same         SearXNG with only the engines Miga uses, no layer of ours in front
  ddgs                 the ddgs library, which several agents use to search without a key
  wigolo               another local search server for agents, reading 3 pages (its maximum)
  no-search            control: no results ever. Whatever it gets right, the model knew by heart

All of them deliver at most 10 results and go through the same leak filter. See evals/README.md.
HELD_OUT=50 skips the 50 questions that `--limit 50` would pick: the ones the code was developed against.
"""
import asyncio
import hashlib
import os
import sys
import time
from importlib.metadata import version
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = Path(os.environ.get("HARNESS_DIR", HERE / ".harness"))
sys.path[:0] = [str(HARNESS), str(HERE)]

import run as harness_run  # noqa: E402
from harness.retrieval import REGISTRY, Hit, Outcome, Retriever  # noqa: E402
from harness.runner import sample_tasks  # noqa: E402
from probe import LEAK_URL, norm, opening  # noqa: E402

os.environ.setdefault("NO_KEY", "unused")   # the base class demands one; auth() never sends it
MAX_RESULTS = 10
HELD_OUT = int(os.environ.get("HELD_OUT", 0))
QUESTIONS = []   # the normalised opening of every question in the benchmark


def is_leak(url, text):
    """A page that publishes the benchmark: its URL names it, or it copies one of the questions. In multi-step tasks
    the query is no longer the question, so the page is compared with all of them."""
    if LEAK_URL.search(url):
        return True
    text = norm(text)
    return any(q in text for q in QUESTIONS)


class Local(Retriever):
    key_envs = ("NO_KEY",)
    method = "GET"

    def auth(self):
        return {}

    def provenance(self):
        return {**super().provenance(), "leak_filter": True, "max_results": MAX_RESULTS, "held_out": HELD_OUT}

    def clean(self, hits):
        return [h for h in hits if not is_leak(h.url, f"{h.title} {h.text}")][:MAX_RESULTS]


class Miga(Local):
    name = "miga"
    endpoint = os.environ.get("BASE", "http://127.0.0.1:8890").rstrip("/") + "/search"
    extra = {}

    def request(self, query):
        return {"params": {"q": query, "language": "en", "limit": 15, **self.extra}}

    def provenance(self):
        # Code and configuration decide the score, so the manifest must tell one version from another.
        h, root = hashlib.sha256(), HERE.parent
        for f in [root / "compose.yml", *sorted((root / "miga").glob("*.py"))]:
            h.update(f.read_bytes())
        return {**super().provenance(), "stack_sha256": h.hexdigest()[:16]}

    def parse(self, data):
        return self.clean([Hit(url=r["url"], title=r.get("title") or "", date=r.get("publishedDate"),
                               snippets=[x for x in (r.get("content"), *(r.get("passages") or [])) if x])
                           for r in data["results"]])


class MigaPages(Miga):
    name = "miga-pages"
    extra = {"passages": 6}


class SearXNG(Local):
    """As an agent that talks to it directly sees it: with every engine down it answers 200 and 0 results, no error."""
    name = "searxng"
    endpoint = "http://127.0.0.1:18995/search"

    def request(self, query):
        return {"params": {"q": query, "format": "json", "language": "en"}}

    def parse(self, data):
        return self.clean([Hit(url=r["url"], title=r.get("title") or "", date=r.get("publishedDate"),
                               snippets=[r["content"]] if r.get("content") else []) for r in data["results"]])


class SearXNGSame(SearXNG):
    name = "searxng-same"
    endpoint = "http://127.0.0.1:18996/search"


class Wigolo(Local):
    name = "wigolo"
    method = "POST"
    endpoint = "http://127.0.0.1:18997/v1/search"

    def request(self, query):
        return {"json": {"query": query, "max_results": 15, "read": 3, "language": "en"}}

    def parse(self, data):
        excerpts = {}
        for e in data.get("evidence") or []:
            excerpts.setdefault(e.get("url"), []).append(e.get("excerpt") or "")
        return self.clean([Hit(url=r["url"], title=r.get("title") or "",
                               snippets=[x for x in dict.fromkeys((r.get("snippet"), *excerpts.get(r["url"], []))) if x])
                           for r in data["results"]])


class Ddgs(Local):
    name = "ddgs"
    endpoint = "python:ddgs"

    def request(self, query):
        return {"query": query, "max_results": 15}

    def provenance(self):
        return {**super().provenance(), "version": version("ddgs")}

    async def fetch(self, query):
        from ddgs import DDGS
        t = time.monotonic()
        try:
            r = await asyncio.wait_for(asyncio.to_thread(lambda: list(DDGS().text(query, max_results=15))), 60)
        except Exception as e:   # the library raises DDGSException both when it is blocked and when there is nothing
            self.log({"query": query, "latency_s": round(time.monotonic() - t, 3), "error": repr(e)})
            return Outcome(query, error=f"{type(e).__name__}: {str(e)[:200]}"), None if "No results" in str(e) else 0.0
        self.log({"query": query, "latency_s": round(time.monotonic() - t, 3), "status": 200, "body": r})
        return Outcome(query, self.clean([Hit(url=x["href"], title=x["title"], snippets=[x["body"]]) for x in r])), None


class NoSearch(Local):
    name = "no-search"
    endpoint = "about:blank"

    def request(self, query):
        return {}

    async def search(self, query):
        self.n_calls += 1
        return Outcome(query, [Hit(url="about:blank", title="No results", snippets=["The search returned nothing."])])


REGISTRY.update({c.name: c for c in (Miga, MigaPages, SearXNG, SearXNGSame, Wigolo, Ddgs, NoSearch)})


def with_questions(load_bench):
    def wrapped(name):
        bench = load_bench(name)
        load = bench.load

        def load_and_note(cache):
            tasks = load(cache)
            QUESTIONS[:] = {opening(t.question) for t in tasks}
            seen = {t.id for t in sample_tasks(bench, tasks, HELD_OUT)} if HELD_OUT else ()
            return [t for t in tasks if t.id not in seen]
        bench.load = load_and_note
        return bench
    return wrapped


if __name__ == "__main__":
    harness_run.load_bench = with_questions(harness_run.load_bench)
    if sys.argv[1:2] == ["failures"]:
        import failures_agent
        failures_agent.register(harness_run)
    harness_run.main()
