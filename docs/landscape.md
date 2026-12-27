# Local web search for agents: what exists

22 Dec 2026. From reading the code and docs of each project, not from running them, unless it says otherwise. Things change
fast; corrections are welcome.

## How agents search
| | Hermes | OpenClaw |
|---|---|---|
| Tools | `web_search`, `web_extract` | `web_search`, `web_fetch` |
| Backends | 11, mostly paid APIs. Local or without a key: SearXNG, DDGS | APIs, plus SearXNG, DuckDuckGo (HTML), Ollama |
| Nothing configured | rotates the free tiers of Exa, Parallel, Firecrawl and Keenable | depends on your credentials; keyless ones are chosen by hand |
| Reading pages with SearXNG | no: it asks for another backend | separate, with `web_fetch` |
| SearXNG with its engines blocked | **"success" with 0 results** ([#158597](https://github.com/NousResearch/hermes-agent/issues/158597)) | an error with the reason |

In Hermes that "success" also keeps its own fallback from starting. It is the problem that started this project.

## Similar projects
| project | ★ | licence | search engines | when they are blocked | pace per engine | reads pages |
|---|---|---|---|---|---|---|
| [wigolo](https://github.com/KnockOutEZ/wigolo) | 5.7k | AGPL | Bing, DuckDuckGo, Wikipedia | error with reasons | 0.25–2 s | HTML, PDF, browser |
| [ddgs](https://github.com/deedy5/ddgs) | 3.1k | MIT | seven, tried in turn | exception | no | basic |
| [open-webSearch](https://github.com/Aas-ee/open-webSearch) | 2.0k | Apache | 12; Bing by default | success with a list of failures | no | HTML, browser |
| [OpenSERP](https://github.com/karust/openserp) | 1.7k | MIT | six, in a real browser | error with a code | 60 a minute | HTML, PDF, browser |
| [mcp-searxng](https://github.com/ihor-sokoliuk/mcp-searxng) | 1.4k | MIT | your SearXNG | error | no | HTML, PDF |
| [free-search-mcp](https://github.com/sweetcornna/free-search-mcp) | 209 | MIT | Yahoo, DuckDuckGo, Bing and more | a note, not an error | about 1 s | HTML, PDF, Office |
| [TinySearch](https://github.com/TinySuiteHQ/TinySearch) | 247 | MIT | its own, or a SearXNG | not checked | not checked | HTML, optional browser |
| [siftdog](https://github.com/siftdog/siftdog) | 7 | MIT | SearXNG or APIs | error with reasons | no | HTML |
| [RustXNG](https://github.com/RustXNG/RustXNG) | | AGPL | SearXNG's, rewritten in Rust; local Wikipedia | not checked | not checked | its own index |
| [web-mcp](https://github.com/panuhen/web-mcp) | 1 | MIT | SearXNG, then a browser | empty success with a note | one for all | HTML, PDF, browser |
| **Miga** | | MIT | Yahoo, Yandex, DuckDuckGo, Brave through SearXNG | error with reasons | 1–45 s, one for each | HTML, PDF |

**When another one suits you better**
- You need crawling, or pages that only work with JavaScript without switching anything on: wigolo or OpenSERP. Miga draws them [if you ask it to](how-it-works.md#pages-drawn-by-a-browser). On 100 real pages wigolo lost 13 good ones and this one 15.
- You already run SearXNG and only want to connect it: mcp-searxng.
- You want a Python library, not a service: ddgs.
- You work mostly with papers: [arxiv-mcp-server](https://github.com/blazickjp/arxiv-mcp-server) keeps those of arXiv on disk and reads their
  LaTeX, and [paper-search-mcp](https://github.com/openags/paper-search-mcp) searches several archives. This one only [reads them](how-it-works.md#papers).

**What this one adds**
- It becomes the native search backend of Hermes and OpenClaw, not one more tool beside the built-in one.
- It paces each engine separately, tens of seconds for the ones that block early.
- It checks that what arrived is the page that was asked for, and there is a test of how often each tool gets that wrong:
  [evals/README.md](../evals/README.md). It also says when only the abstract of a paper arrived.
- It speaks MCP, SearXNG and Firecrawl on one address, so most agents need no plugin: [connect.md](connect.md).
- It is small: about 4,300 lines of Python, and a fourth of them only install it, keep it running and connect the agents.

Clear errors, protection against internal addresses, PDF reading and passage selection are common by now; they are not
what sets it apart.

## Measured and left out
- **Reranking with a model.** On 107 queries, a small CPU model moved the answer into the first 5 results in 74 cases
  instead of 70, at 162 ms per query. Too little for now.
- **Choosing passages by meaning.** Measured on 24 December 2026 with [these 1,185 questions](how-it-works.md#when-the-page-says-it-in-other-words).
  The best for its weight was a table with a vector for each piece of a word, with no model to run
  ([blink-multilingual-64M-int8](https://huggingface.co/minishlab/blink-multilingual-64M-int8/tree/6221f95907a4522e78e9e7663ec65bf86edcffa7)); the neural
  models that were tried took much longer and brought no more. On top of the fragments of words, it brings 693 answers instead of 632 of 804 in the
  same language, and 294 instead of 238 of 381 between English and Spanish, but none in the searches that agents had made (42 instead of 43 of 56).
  It costs 76 MB of disk, some 135 MB of memory and 60 ms per search: nearly twice the memory at rest, for a service whose point is to weigh little.
- **Wikipedia's own API** as a second source: it turned down about 85% of anonymous queries with a rate limit.
