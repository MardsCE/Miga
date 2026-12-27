<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/banner-dark.svg">
  <img alt="Miga: web search and page reading for AI agents. On your machine, no API keys, and it says so when it fails." src="docs/img/banner-light.svg">
</picture>

**English** · [Español](README.es.md) · [Connect an agent](docs/connect.md) · [How it works](docs/how-it-works.md) · [Alternatives](docs/landscape.md)

The part of an AI agent that searches the web and reads pages, on its own: it runs on your machine and works with the agent you
already use. *Miga* (say MEE-gah) is Spanish for *crumb*: it follows the trail to the page your agent asked for and, if there is no
bread at the end, it says so.

- **Searches** Yahoo, Yandex, DuckDuckGo and Brave through SearXNG, with a cache and a careful pace, to avoid blocks.
- **Reads** pages and PDFs as clean text. Every search already brings the matching passages of the first pages.
  From arXiv it takes the web version of a paper, which keeps the tables and formulas that a PDF loses.
- **Says so when it fails.** A bot check, a login or an empty page comes back as an error with
  the reason, not as if it were the page. If only the abstract of a paper arrived, it warns and, when the page gives it, says where the PDF is.
  Some still get through: see the [results](#results).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/check-dark.svg">
  <img alt="The same PubMed article asked to two readers. One hands over a footer link as the article; Miga answers that the site sent a bot check." src="docs/img/check-light.svg">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/crumbs-dark.svg">
  <img alt="" src="docs/img/crumbs-light.svg">
</picture>

## Install
Nothing is needed first: no Docker, no Python, no administrator. It downloads about 120 MB, takes 220 MB of disk, all in one folder (`~/.miga`), and about 110 MB of
memory at rest, or 45 after a quarter of an hour without searches (on Linux: [how that compares](evals/README.md#memory-and-processor)).

### Let your agent do it
Paste this into Hermes, OpenClaw, Claude Code, Codex, or any other agent that can run commands:

```text
Install Miga for yourself, following this guide:
https://raw.githubusercontent.com/MardsCE/miga/HEAD/docs/agent-install.md
```

### Or with one command
Change `hermes` for [your agent](#works-with), several of them, or `all`.

**Linux, macOS, or Windows with WSL:**

```bash
curl -fsSL https://github.com/MardsCE/miga/releases/latest/download/install.sh | sh -s hermes
```

**Windows, in PowerShell:**

```powershell
$env:MIGA_AGENTS = "hermes"; irm https://github.com/MardsCE/miga/releases/latest/download/install.ps1 | iex
```

From then on it starts with your computer. The same command updates it, and if the new version does not work on your computer, the one you had stays.

What it can do from a terminal. On Windows, write `~\.miga\bin\miga` instead:

```bash
~/.miga/bin/miga                      # is it working? Also at http://127.0.0.1:8890
~/.miga/bin/miga connect claude       # gives it to another agent
~/.miga/bin/miga disconnect claude    # takes it away, and puts back what that agent had
~/.miga/bin/miga browser on           # reads the pages that need JavaScript too, with the browser you have
~/.miga/bin/miga uninstall            # disconnects them all and deletes everything
```

Every change is installed, used, updated and uninstalled by a program on Windows, macOS and Linux, with Intel and ARM processors. With people it is newer:
[tell us](https://github.com/MardsCE/miga/issues) how it goes. Rather have it in Docker? [That works too](docs/connect.md#with-docker).

## Works with
| | |
|---|---|
| **One command:** `miga connect NAME` | `claude` · `claude-desktop` · `codex` · `opencode` · `gemini` · `cursor` · `vscode` · `hermes` · `openclaw` |
| **Anything with MCP** | `http://127.0.0.1:8890/mcp`, or a [command](docs/connect.md#mcp-by-command) if it only accepts commands |
| **Anything with a SearXNG setting** (Open WebUI, LangChain...) | `http://127.0.0.1:8890`, or [`/passages`](docs/connect.md#anything-that-takes-a-searxng-address) if it does not open the pages itself |
| **Anything with a Firecrawl setting** (its official Python and JavaScript clients...) | `http://127.0.0.1:8890` and any key |
| **Your own code** | `GET /search?q=` and `GET /read?url=`, in JSON ([API](docs/how-it-works.md#http-api)) |

What was tested and how, agents in containers or on other machines, and what connecting changes: [docs/connect.md](docs/connect.md).

## How it works
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/flow-dark.svg">
  <img alt="Your agents ask over MCP, SearXNG, Firecrawl or HTTP. Miga searches, reads and checks, all on your machine; only the queries and the page downloads go out." src="docs/img/flow-light.svg">
</picture>

## Results
### What it costs to run
<picture>
  <source media="(min-width: 641px) and (prefers-color-scheme: dark)" srcset="docs/img/weight-dark.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/weight-narrow-dark.svg">
  <source media="(max-width: 640px)" srcset="docs/img/weight-narrow-light.svg">
  <img alt="The same 12 pages and 4 searches. Memory while working, in MB: Miga 237, wigolo 1,702, TinySearch 1,229. Memory at rest five minutes later: 104, 782, 896. Processor seconds to read the 12 pages: 6, 427, 62." src="docs/img/weight-light.svg">
</picture>

Miga's figures include its SearXNG. The others do more with theirs: an embedding model of their own, and a browser for the pages that need one. Of its 4 searches, TinySearch
brought text in 1; the other two, in all. They ran in containers, and Miga
as it is installed, without one. Medians of three rounds on 27 December 2026, all three at the same time on the same computer. [Every figure](evals/README.md#memory-and-processor).

### Finding the answer
60 questions that had never been used while writing Miga, asked to it and to [wigolo](https://github.com/KnockOutEZ/wigolo) on the night of 26 December 2026, two ways each. A full
crumb is a question that a model answered right with nothing but the text that the search brought. Another model graded the answers, without knowing which tool was behind:

<picture>
  <source media="(min-width: 641px) and (prefers-color-scheme: dark)" srcset="docs/img/answers-dark.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/answers-narrow-dark.svg">
  <source media="(max-width: 640px)" srcset="docs/img/answers-narrow-light.svg">
  <img alt="60 questions, a crumb for each. Reading pages, with Miga 46 were answered right and no search failed, in 1.6 seconds and 1,502 tokens; with wigolo at its best 35, and 9 searches failed, in 8.5 seconds and 4,140 tokens. Without opening pages, with Miga 42 and none failed, in 0.8 seconds and 773 tokens; with wigolo as it comes 37, and 10 failed, in 0.9 seconds and 1,789 tokens." src="docs/img/answers-light.svg">
</picture>

<details>
<summary>The same, in a table</summary>

| | Answered right | Wrong | "I don't know" | Failed searches | Seconds, median | Tokens, median |
|---|---|---|---|---|---|---|
| **Miga**, reading up to 6 pages (its default) | **46** | 4 | 10 | **0** | 1.6 | 1,502 |
| wigolo at its best: `deep`, reading 3 pages | 35 | 3 | 22 | 9 | 8.5 | 4,140 |
| **Miga**, without opening pages | 42 | 4 | 14 | **0** | **0.8** | **773** |
| wigolo, without opening pages (its default) | 37 | **1** | 22 | 10 | 0.9 | 1,789 |

A failed search counts as "I don't know": the model got an error and nothing else.
</details>

**What this says, and what it does not:**
- **The difference is in the searches that fail.** Miga had the right answer to the 9 that failed in wigolo at its best. In the other 51 they tie: 37 and 35.
- **It depends on the connection.** On ours, Bing nearly always answered wigolo with something else, and it was left with DuckDuckGo. Neither Yahoo nor Brave was of any use to Miga. On
  yours either may do better.
- **How sure it is.** By chance alone, a difference like 46 against 35 would come up 3 times in 100. Like 46 against 37, wigolo as it comes, 9 in 100. And like 42 against 37, one in three:
  that one says nothing.
- **It is a small test, and it is ours:** one night, one computer, questions in English about a single fact. How to decide it was written down before asking the first one.
- **wigolo does more:** it opens a browser when a page needs it, goes through whole sites and has ten tools. Here it was only asked to search.

[How it was done, and the five rounds before it](evals/README.md#searching-against-wigolo). In the first of them Miga did worse.

### Reading the right page
<picture>
  <source media="(min-width: 641px) and (prefers-color-scheme: dark)" srcset="docs/img/results-dark.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/results-narrow-dark.svg">
  <source media="(max-width: 640px)" srcset="docs/img/results-narrow-light.svg">
  <img alt="100 real pages. Handed over something else as if it were the page: Miga 7, wigolo 11, OpenClaw web_fetch 12. Lost a good page, of 72: 15, 13, 20. Seconds to read them all: 20, 120, 50." src="docs/img/results-light.svg">
</picture>

100 addresses drawn at random from Hacker News and Wikipedia, each read once by every tool on 22 December 2026, and judged without
knowing which tool had read them. **It is not the best at everything:** wigolo opens a browser
when it has to, so it lost fewer good pages. And 7 against 11 is a small difference, which could be chance.

Whether agents that take several steps do better with it has not been measured yet. How the test was done, its limits and every verdict: [evals/README.md](evals/README.md).

## What to expect
- **Private, not anonymous.** What leaves your machine is the query to public search engines and the download of the pages it reads. Nothing
  else is contacted. Those sites see your IP address, like with a browser.
- **It runs as you, not in a container,** but what parses the pages gives up its permissions first. On Windows a part of them stays: [what each system
  stops](docs/how-it-works.md#if-a-page-takes-over-what-reads-it).
- **Search engines can block you.** It scrapes them, with care, but they can change or refuse, and it may go against their terms of use:
  check them before using it in a product. When they fail, the agent is told so, not "0 results".
- **Pages that need JavaScript** are read only if you ask for it: `miga browser on` draws them with the Chrome, Edge or Brave that you have, [apart from
  yours](docs/how-it-works.md#pages-drawn-by-a-browser). Those protected by Cloudflare are not opened. It says so either way.
- **Papers: open ones, mostly.** Many publishers turn programs away (Elsevier, IEEE, ACM, Science), and it says so. It does not look for a copy
  elsewhere. [Details](docs/how-it-works.md#papers)
- **It requests nothing from Reddit,** whose `robots.txt` excludes programs. The snippets that search engines show do arrive. From X it
  reads, as an experiment, the text of a single post. [Details](docs/how-it-works.md#reddit-and-x)
- **General web only:** no image, news or video search.

Something else may suit you better: [docs/landscape.md](docs/landscape.md).

<details>
<summary><b>What is in this repo, and what it depends on</b></summary>

| | |
|---|---|
| `miga/` | The service: search, reading, HTTP API and MCP |
| `packaging/` | The installers, and what a release brings |
| `compose.yml`, `Dockerfile` | The same, in Docker |
| `.github/` | Tests every change, and publishes a version only after installing it |
| `miga/plugins/` | The Hermes and OpenClaw plugins |
| `evals/` | Benchmarks and how to repeat them |
| `CHANGELOG.md` | What is new in each version |
| `tests/` | `uv sync && .venv/bin/python -m tests` |
| `docs/img/make.py` | Draws the pictures on this page |

| piece | what for | licence |
|---|---|---|
| [SearXNG](https://github.com/searxng/searxng) | querying the search engines; runs unmodified, as a separate program | AGPL-3.0 |
| `trafilatura`, `lxml` | getting the clean text of a page | Apache-2.0, BSD |
| `pypdf` | reading PDFs | BSD |
| `httpx`, `httpcore` | downloading over HTTP/2 and checking which address it connects to | BSD |
| `starlette`, `uvicorn` | HTTP server | BSD |

Seven direct ones, 29 packages in all and 26 more for SearXNG, pinned in `uv.lock`. The cache, the pace per engine and the passage selection (BM25) are our own code.
The plugins install nothing.
</details>

## Licence
[MIT](LICENSE). SearXNG is AGPL-3.0; it is downloaded from its authors and runs unmodified, as a separate program. Not affiliated with SearXNG or Firecrawl: it only
speaks the same formats.
