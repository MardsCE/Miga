# search-stack

**English** · [Español](README.es.md)

Local, open web search **for AI agents** (Hermes, OpenClaw or your own). It is not an agent: it is only the piece that
searches and reads. It runs on your machine, needs no API keys, and comes with the tests that measure it.

- **Searches** Yahoo, Yandex, DuckDuckGo and Brave through SearXNG, with a cache and a pace that avoids getting blocked.
- **Reads** pages and PDFs as clean text. Every search already brings the matching passages of the first pages.
- **Says so when it fails.** If the search engines block you, the agent gets an error with the reason, not "0 results".

## Install
You need Docker (Linux, or Docker Desktop on macOS and Windows with WSL; so far tested on Linux). Its two
images take about 530 MB of disk; at rest it uses about 300 MB of memory.

```bash
./install.sh            # starts the service at http://127.0.0.1:8890
./install.sh hermes     # and makes it Hermes' search and page reader
./install.sh openclaw   # and connects it to OpenClaw
```

To update: `git pull` and run it again. To undo: `./install.sh remove hermes` (or `openclaw`) puts back the backends you had,
and `./install.sh remove` stops the service.

## Connect your agent
| agent | how | what it gets |
|---|---|---|
| **Hermes** | `./install.sh hermes` | `web_search` and `web_extract` use this service, and only this one (see below) |
| **OpenClaw** with web providers (tested on 2026.12.18) | `./install.sh openclaw` | `web_search` uses it, and a new tool, `local_web_read`, reads pages in place of `web_fetch` |
| **OpenClaw**, older (tested on 2026.2.17) | the same | two new tools: `local_web_search`, and `local_web_read` in place of `web_fetch` |
| **Anything with MCP** | HTTP server `http://127.0.0.1:8890/mcp` | tools `web_search` and `web_read` |
| **One that already talks to SearXNG** | change its URL to `http://127.0.0.1:8890` | the same JSON for web search, with a cache and clear errors |
| **Your own** | `GET /search?q=` and `GET /read?url=` | JSON; see the [API](docs/how-it-works.md#http-api) |

In Claude Code, for example: `claude mcp add --transport http search-stack http://127.0.0.1:8890/mcp`

The installer also turns off two things that would go around this service, and `remove` puts them back:
- **Hermes** sends whatever a backend could not find or read to hosted services (Exa, Parallel, Firecrawl, Keenable):
  `web.keyless_rescue`.
- **OpenClaw**'s `web_fetch` always downloads the page by itself first, whatever is installed: `tools.web.fetch.enabled`.

Other cases:
- **Agent in another container:** join it to the network `search-stack_default` and use `http://search-stack:8890`.
- **Agent on another machine:** set `BIND` and `HOSTS` in `.env` (see `.env.example`), and the address in `SEARCH_STACK_URL`
  (Hermes) or `plugins.entries.search-stack.config.baseUrl` (OpenClaw). There is no password: trusted networks only.

## Results
**Does it pass off something else as the page?** 51 invented pages on a closed network (25 that are not the page: bot checks, logins, "not
found"...; 3 incomplete; 23 good ones), read by each tool over MCP on 22 December 2026:

| | Not the page, handed over as if it were (of 25) | Incomplete, unannounced (of 3) | Good page, facts lost (of 23) | Good page, refused or doubted (of 23) |
|---|---|---|---|---|
| **search-stack** | 0 | 0 | 0 | 0 |
| [wigolo](https://github.com/KnockOutEZ/wigolo) 0.4.0 | 1 | 1 | 7 | 4 |
| [TinySearch](https://github.com/TinySuiteHQ/TinySearch) 0.7.6 | 21 | 3 | 1 | 0 |

We wrote the pages and corrected our reader with them, so this shows that the check works, not that it is the best on the real web. Before the
corrections it handed over 16 of the 25.

**Do agents answer better with it?** Not known yet: the current version has not been measured against the others.

How it was measured, what biases it has and how to repeat it: [evals/README.md](evals/README.md).

## What it does and does not do
- **No API keys and no accounts.** What leaves your machine is the query to public search engines and the download of the
  pages it reads (6 per search, plus replacements for those that fail). Nothing else is contacted, unless you turn on
  `ARCHIVE=1` to look for blocked pages in the Internet Archive.
- **It says when something is wrong.** A bot check, a login, a "page not found" or an empty app served as if it were the page
  comes back as an error, and a page that arrives incomplete says so. [How](docs/how-it-works.md#is-it-really-the-page)
  Results that have nothing to do with the query are left out, or come with a warning.
- **It is not anonymous:** search engines and sites see your IP address, like with a browser. Searches stay on your disk for
  24 h.
- **It scrapes search engines.** They can change their pages or block you, and it may go against their terms of use: check
  them before using it in a product.
- **It does not open** pages that require JavaScript or are protected by Cloudflare, and says so.
- **It requests nothing from Reddit,** whose `robots.txt` excludes programs: reading one of its links is an error that says so. The
  snippets of its posts that search engines show do arrive. From X it reads, as an experiment, the text of a single post.
  [Details](docs/how-it-works.md#reddit-and-x)
- **It searches the general web**, not images, news or videos. Everything has been measured in English so far.

What else exists, and when it suits you better: [docs/landscape.md](docs/landscape.md).

## In this repo
| | |
|---|---|
| `search_stack/` | The service: search, reading, HTTP API and MCP. [How it works](docs/how-it-works.md) |
| `searxng/` | SearXNG's configuration |
| `plugins/` | The Hermes and OpenClaw plugins |
| `evals/` | Benchmarks and how to repeat them |
| `tests/` | `uv sync && .venv/bin/python -m unittest discover -t . tests` |

## Dependencies
| piece | what for | licence |
|---|---|---|
| [SearXNG](https://github.com/searxng/searxng) | querying the search engines; runs unmodified in its own container | AGPL-3.0 |
| `trafilatura`, `lxml` | getting the clean text of a page | Apache-2.0, BSD |
| `pypdf` | reading PDFs | BSD |
| `httpx`, `httpcore` | downloading over HTTP/2 and checking which address it connects to | BSD |
| `mcp`, `pydantic` | MCP server | MIT |
| `starlette`, `uvicorn` | HTTP server | BSD |

Nine direct ones, 47 packages in all, pinned in `uv.lock`. The cache, the pace per engine and the passage selection (BM25)
are our own code. The plugins install nothing.

## Licence
[MIT](LICENSE). SearXNG is AGPL-3.0; it runs unmodified in a container of its own.

## Next
- A question set in Spanish, and recent news.
- Pages with JavaScript, with an optional local browser.
