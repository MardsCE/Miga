# Changes

## 0.2.0 (24 December 2026)
Faster, lighter on tokens, and with more ways to notice that something went wrong. **To update,** run again the command you installed it with.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/MardsCE/Miga/v0.2.0/docs/img/answers-dark.svg">
  <img alt="30 questions, a crumb for each. Reading pages, Miga brought 25 answers with no failed search, in 1.8 seconds and 1,586 tokens; wigolo 20, with 5 failed, in 3.9 seconds and 3,222 tokens. Without opening pages, Miga brought 24 with none failed, in 0.9 seconds and 784 tokens; wigolo 17, with 5 failed, in 0.9 seconds and 1,785 tokens." src="https://raw.githubusercontent.com/MardsCE/Miga/v0.2.0/docs/img/answers-light.svg">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/MardsCE/Miga/v0.2.0/docs/img/weight-dark.svg">
  <img alt="The same 12 pages and 4 searches. Memory while working, in MB: Miga 320, wigolo 1,624, TinySearch 1,365. Memory at rest five minutes later: 201, 788, 967. Processor seconds to read the 12 pages: 8, 341, 65." src="https://raw.githubusercontent.com/MardsCE/Miga/v0.2.0/docs/img/weight-light.svg">
</picture>

How it was measured, the rounds that went worse and the limits of the test: [evals](https://github.com/MardsCE/Miga/blob/v0.2.0/evals/README.md).

**Faster**
- The slowest page no longer decides how long a search takes: each page that arrives makes the wait for the rest shorter. In 160 recorded searches, against
  waiting for all of them up to 5 seconds, the median goes from 2.3 to 1.8 seconds, and 9 of 10 from under 4.2 to under 2.3, with the same 76 answers.
- Nor does the slowest search engine. Each one is asked on its own, and one that hangs does not hold up the others.
- Sites that turned Miga away are left alone for some hours instead of being tried in every search.

**Fewer tokens**
- A search brings what matters instead of always filling its limit: 2,312 → 1,691 tokens in the median of 482 recorded searches, with 247 of the 250 answers it brought before.
- Reading a page with a question returns up to 8,000 characters instead of 12,000, unless you ask for more.
- Shorter tool descriptions, which every conversation pays for: 471 → 395 tokens.

**Lighter**
- The processes that read pages close after a minute without work, and open again while the engines answer.
- A quarter less processor per page, and 40 MB less in each of those processes.

**More reliable**
- It notices the engines that block by answering something else, and rests them.
- It notices when only a part of a page arrived, recovers the rest when it can and warns when it cannot.
- It asks another engine when only one answered and found little, and recovers within seconds when your network comes back.
- Names such as `my_table` no longer arrive as `my\_table`.
- Pages dropped halfway no longer leave threads and open files behind.

**New**
- [`/passages`](https://github.com/MardsCE/Miga/blob/v0.2.0/docs/connect.md#anything-that-takes-a-searxng-address), an address for programs that take SearXNG but never open a page, such as LangChain:
  each result already says what the page has about the query.

## 0.1.0 (23 December 2026)
First version: search through SearXNG, page and PDF reading that says when it fails, MCP, and the SearXNG and Firecrawl formats.
