# How it searches and how it reads

## Search (`miga/search.py`)
SearXNG sends every query to every engine and does not cache results, which gets a home connection blocked quickly.
This service sits in front of it and adds:

- **A pace per engine** (`PACE`): Yandex every 1 s, Yahoo every 2 s, DuckDuckGo every 15 s, Brave every 45 s. Each query
  goes to the engines that are free. If only Yandex is, which alone finds much less, it waits up to 1.5 s for a second; if none is, up to 20 s.
- **Searches sent together share the engines.** Agents often send several at once. The first used to take every engine, and the others waited for their next
  turn. Now each takes one, and what is left 0.03 s later is for whoever wants company. Yahoo or DuckDuckGo alone find as much as with Yandex: 17 answers of 20
  against 17, and 36 of 40 against 35. In 60 recorded searches sent two at a time, both are back in 0.9 s instead of 1.8, with no fewer answers and with
  fewer requests. A search on its own asks all that are free, as before; when only Yahoo or DuckDuckGo is, it no longer waits for a second one, unless that one
  takes more than 1.5 s or brings fewer than 5 results. Each engine keeps its pace, and one that refuses is left alone at once, also by the searches that were waiting for their turn with it.
- **Rest after a failure, depending on the failure** (`COOLDOWN`), doubling each time it happens again:

  | failure | first rest | longest |
  |---|---|---|
  | network (timeout, DNS) | 3 s | 10 s |
  | other error | 1 min | 15 min |
  | block (CAPTCHA, 403, 429, or answers about something else) | 3 min | 1 h |

  Rests survive a restart. If the first round brings nothing, or nothing to do with the query, a second one tries the remaining engines,
  and once more those that only took too long. It also does when a single engine answered and found less than half of the query's words.
- **The slowest engine does not decide how long a search takes.** SearXNG answers when its last engine does, so one that hung made everyone wait 4 s. Here
  each engine gets a request of its own, and once one has found what was asked (5 results or more, one with half of the query's words, and none hidden), the
  others get half a second more. Of 122 answers of healthy engines, one came later than that. A late answer is not used, but it still tells how that engine is doing.
  The answers are put together with SearXNG's own rules: on 38 recorded searches, the same pages, texts, scores and order as its code gives.
- **Blocks in disguise are noticed.** An engine may not refuse a program, but hand it the results of someone else's search: after a morning of
  heavy testing, Yahoo answered a question about sourdough with books in Turkish, or with nothing. That passes for an answer. When it happens twice
  in a row while another engine does find what was asked, it counts as a block: the engine rests and what it brought is left out. In 121 searches
  recorded while Yahoo worked, it never happened once.
- **Results that nobody can open are left out.** Since November 2026 Brave often hides where its results lead behind an address of its own, and what arrives through SearXNG has
  no site: `http:///go/v1/...`. It depends on the query. That counts as a failure of the engine, so it rests and another one is asked. Miga does not undo what Brave hides.
- **A cache** (SQLite, 24 h; `MIGA_CACHE_HOURS`). Empty answers are not stored. Identical queries at the same moment go out once.
  It is written in the background: every 4 MB it has to be sure that they are on the disk, and when other programs kept it busy that took up to 21 s, in which
  that search waited, and often the whole service with it. The shortest goes first, so that an engine rests is written down before the pages. If the disk does not
  keep up, some pages are not kept, and stopping Miga waits 3 s at most for each of its three tables, plus what is being written. What is short is kept even then.
- **503 with the reason when the engines failed.** "They blocked us" is not "there is nothing about this"; the latter is
  still a 200 with no results.
- **400 for an engine that does not exist.** SearXNG silently queries all of them instead.
- **Results that have nothing to do with the query are left out** (`related.py`): those that share no word with it in their title,
  snippet or address. `left_out` says how many. When even the closest result has less than 35% of the query's words, `note` warns that
  they may be about something else, and nothing is hidden: the engine may have corrected a spelling.
- **`coverage`** in `/health`: the same measure for each engine. Near 0 means junk that looks like success.

Why it matters: asked in Chinese or Vietnamese, Yandex often answers with anything, porn included. In 31 such searches of ours, 42% of
the results shared nothing with the query; in English, 3%. On 107 searches in English whose answer was known, none of the 124 results it
would leave out had it. What it cannot catch: a result that shares one common word and nothing else.

### Why these four engines
Probe of 22 Dec 2026, 15 SimpleQA Verified questions, from one home connection:

| engine | with results | answer in the snippets | decision |
|---|---|---|---|
| yahoo | 15/15 | 12 | base |
| yandex | 15/15 | 7 | base (13 pages that publish the benchmark were discarded) |
| duckduckgo | 7/15 | 7 | occasional: CAPTCHA at a high pace |
| brave | 3/15 | 3 | occasional: 429 very soon |
| seznam, fynd, purili | 12–15/15 | 1 | out |
| bing | 11/15 | 0 | out: does not block, but returns unrelated results |
| mojeek | 0/15 | 0 | out: access denied from the first query |

In an earlier pass of 10 questions google, qwant, startpage, yep, gmx and 14 others also returned nothing. Marginalia asks
for an API key. Wikipedia and Wikidata require a public contact address that Wikimedia receives.

Your network may differ: `evals/probe.py` repeats this test, and `MIGA_ENGINES` in `.env` picks the engines. The SearXNG image is
pinned by digest; after updating it, run the probe again.

### SearXNG (`miga/searxng.py`)
With Docker it runs in a container of its own. Without Docker, Miga runs it. Either way it is unmodified, in a separate process that only speaks HTTP with
Miga, and with the same settings: `compose.yml` carries a copy of `miga/searxng.yml`, and a test compares them. With `SEARXNG_URL` somebody else runs it.

- **It comes from its authors**, as the source of one fixed commit, once. Only a sixth of it is kept, what our four engines need: 5 MB instead of 25. The
  names and contents of those files must give the digest written in the code, and the folder appears whole or not at all.
- **It opens when somebody may search**: at the first search, or when an agent connects. After 15 minutes without a search it closes. That saves
  60 MB, and up to 1% of a processor core that it spends doing nothing. Opening again takes about a second, and it keeps the cookies of the engines.
- **Its connections last as long as it does.** The library that makes them forgot one after two minutes without use, and opening another took 0.42 s with Yandex and 0.22 s with Yahoo.
  Now it is 15 minutes, with a small packet every 30 s, because many routers forget a connection where nothing passes. DuckDuckGo and Yahoo close theirs sooner, and Yahoo in a way that the
  library only notices when it asks again. Then the question goes out once more, but only if it failed before it could have reached the engine: one that reads it and hangs up does not
  get it twice.
- **After a sleep, or on another network, it opens new ones.** The old ones may be dead, and nothing says so. Up to 0.6.0 every search waited for them in vain: in a virtual machine put to
  sleep for 20 seconds, three in a row took 11, 19 and 23 s and brought nothing. Now each connection remembers how long the computer had slept, and its address, when it was
  opened. If a router drops one without a word, the packets notice in some 45 s, and a search before that takes 7 s, once. In Docker SearXNG runs without this.
- **There is one at most.** If it dies or stops answering, the same search opens another one. If that happens again, the waits grow: 4 s, 8 s... up to a minute.
- **It never outlives Miga.** It holds one end of a pipe, and Miga the other. The system closes Miga's end however Miga ends, even if it is killed, and
  then SearXNG ends too. It is the same on Windows, macOS and Linux.
- **Nobody else uses it by accident.** It listens on 127.0.0.1 only, on a free port, and answers only to addresses that begin with a key that is new each time.
- **It contacts nobody but the engines.** Of its plugins, only those that answer something are loaded (units, time zones, hashes). The one that removes
  tracking from addresses downloads its rules from a third party at every start, and took two thirds of the processor of a search.

**The first searches after a start were slow, and it was the disk.** An engine has 4 s to answer, and SearXNG used to spend them on two things that wait for it.
It writes down the cookies of each engine while that engine answers, and waits until the disk confirms: up to six times the first time. And without Docker
it read 3 MB of the library that makes its connections in small pieces, also the first time. When other programs keep the disk busy, each of those waits can take
a tenth of a second or much more, so healthy engines ran out of time and a second round was needed. Now the notes do not wait for the disk (nothing is lost: they
are thrown away at every start), and the library is read before the first search:

| first search after a start, seconds each engine took | before | now |
|---|---|---|
| each confirmation takes 0.4 s: Yahoo, DuckDuckGo | 4.0 (out of time), 3.1 | 1.5, 0.7 |
| the disk serves 20 reads per second: Yahoo, DuckDuckGo, Yandex, Brave | 4.1, 3.3, 3.0, 3.2 | 1.9, 1.1, 0.9, 0.9 |
| a disk with nothing else to do: Yahoo, DuckDuckGo | 1.4, 0.5 | 1.4, 0.5 |

Each row is one of the two things alone, with imitated engines that always take 0.45 s: the rest is what SearXNG adds. What Yahoo has left is its own: the first
time, it wants two more requests to hand out its cookie.

## Reading (`miga/reader.py`, `workers.py`, `extract.py`, `papers.py`, `passages.py`)
1. **Download** over HTTP/2 with an honest User-Agent. Of 352 pages from real searches, 127 answered 403 over HTTP/1.1 and
   61 of those opened with HTTP/2. Most of the rest are Cloudflare challenges, which it does not try to get around.
2. **Extract**: HTML to Markdown with trafilatura, PDF with pypdf, and arXiv's web versions with [our own code](#papers), in separate
   processes with time and memory limits. Data tables are kept, with the lists inside their cells. Text a visitor cannot see is dropped: it is where instructions for an
   agent are usually planted. The backslashes that Markdown needs are taken out again, except in code and formulas, so `my_table` does not arrive as `my\_table`.
3. **Select**: given a query, it returns only the [passages that match it](#how-much-comes-back). A table that
   matches is returned whole up to 4,000 characters; in longer ones, every piece repeats the header row.
4. **Fall back**, only with `MIGA_ARCHIVE=1`, to the Internet Archive when a page is blocked or gone, and say so, with the date of
   the copy. It is off by default because it tells a third party what is being read. It takes several seconds, so it never
   happens while searching. URLs with a query string are never sent there, because they may carry private data.
5. **Draw** (`browser.py`), only if you switch it on with `miga browser on`, the pages that arrive empty or nearly so because JavaScript makes them, with the Chrome, Edge or
   Brave of the computer. It takes some 6 seconds, up to 12, so it never happens while searching. [How, and what it can touch](#pages-drawn-by-a-browser).

A search that reads pages wants 6 of the first results and downloads 8 at once, so that one that fails or is slow already has a substitute. It does not wait
for all of them, because the first ones bring nearly everything. In 160 recorded searches with a known answer, 100 of them single steps of a longer question:

| pages waited for | answers in the text | seconds: median | 9 of 10 under |
|---|---|---|---|
| none, only snippets | 59 | 0.81 | 1.01 |
| 1 | 69 | 1.32 | 1.71 |
| 2 | 74 | 1.42 | 1.84 |
| 3 | 75 | 1.63 | 2.15 |
| all, up to 5 s | 76 | 2.32 | 4.24 |
| **as it does now** (3.9 on average) | 76 | 1.79 | 2.33 |

So every page that arrives makes the wait for the rest shorter (`PATIENCE`): with one or two pages in, the others get as long again as those took, at least
half a second; with three, half of that; with four, a quarter; with five, a tenth of a second. The limit for all is 5 seconds, and what is missing by then
is left out. Two other ideas were tried on the same recordings and dropped: downloading as soon as the first engine answers (0.06 s less, and
1.8 downloads thrown away in each search), and stopping when a page has most of the query's words (faster, but it lost answers).

With two pages in, it only waits for those that have begun to arrive (`BEGUN`): most of what a page takes is the time until it begins. The table is from before that. With 40 of
those searches, three times each, the median went from 1.64 s to 1.46, and 9 of 10 from under 2.12 to under 1.88, with the same 27 answers. It reads somewhat fewer pages, 2.9 instead of 3.2; in all
160, simulated, one of every 75 with the answer goes unread, but another one or the snippets had it.

It skips video and social sites, and those that turned it away. A third of the pages fail, nearly always because the site refuses programs or needs JavaScript,
and it does so every time: of 119 visits to a site that had refused, 118 were refused again. So searches leave such a site alone for 6 hours after the first
refusal (after the second, if it only needs JavaScript), and for 24 if it is still closed afterwards; asking for one of its pages with `web_read` always tries.
Pages are cached for up to 6 h (`fresh` skips the cache).

The processes that parse pages are most of what the service weighs. When nobody has read anything for a minute they are closed, and they open again
while the engines answer or the page downloads, so the wait is not noticed. Where it was, because opening them once took over 1.5 s (a busy disk, and little memory to spare), the process that
the others are copied from stays 15 minutes more, with some 45 MB: with the files out of memory, 9 of 24 openings took over 5 s, and from it none of 21 took over 0.05. Windows cannot copy them. On Linux, macOS and Windows alike, a page has 10 seconds and 768 MB (on a Mac, from
macOS 12, and there it is not exact: with Apple silicon it got to 1 GB), one that hangs or breaks its process harms no other, and none of those processes is left behind if the service is killed.

It does not consult `robots.txt`: it opens single pages that somebody asked for, it does not crawl.

### How much comes back
Everything an agent receives is paid for in tokens, and again in every later turn. So an answer is as long as what the pages have to say:

- **Search**: up to 6,000 characters of passages from all the pages together (Chinese, Japanese, Korean, Thai and the like count double,
  because they cost a model at least that). Passages have some 400 characters, end with a sentence, and are ranked together with BM25, by
  their words and by [fragments of them](#when-the-page-says-it-in-other-words). The first half goes to the best ones, whatever their score;
  the second half only to those that score at least 55% of what the best one does.
- A passage that says what another one already said, with no new figure, is left out, and so is the snippet of a result when its own
  passages contain it (`repeated` in the JSON, where the snippet stays).
- The passages of a page keep its order. Those that follow one another arrive as one; `[...]` marks what was skipped.
- **Read**: 12,000 characters from the top or, with a `query`, up to 8,000 of what matches it and the first passage of the page, which says
  what it is. `max_chars` changes both.

Before and after, with the same recorded results and pages (tokens counted with o200k, the tokenizer of recent OpenAI models):

| | tokens per search, median | 90% need less than | answers that arrive |
|---|---|---|---|
| 198 questions used to choose the settings, in 11 languages | 2,350 → 1,640 | 3,398 → 2,686 | 165 → 164 of 179 |
| 284 searches that agents had made, not looked at before | 2,284 → 1,751 | 2,734 → 2,441 | 85 → 83 of 266 |

The second group are single steps of questions that take several, so most were never going to bring the final answer. Read by hand: of the
three answers it lost, one still arrives in other words and two were passing mentions that did not answer the search. The settings were first
chosen with one half of the first group and lost three answers in the other half, so they were made more generous; only then was the second
group opened.

Choosing the passages took about a quarter less CPU than before: 11 ms per search instead of 14 in the second group. What comes next added 5 ms.

### When the page says it in other words
Looking only for whole words, `gotas` does not find `gota`, nor `refrigerators` a `refrigerator`, nor `hipertensión` an article about
`hypertension`. So the words are also looked for by pieces of four letters, with the same BM25, and the two scores are added, the pieces
counting twice. Languages that do not separate words were already compared by pairs of characters and stay as they were.

On 24 December 2026 we compared this with leaving it as it was. 1,185 questions that were not looked at until everything was decided, each with
pages where somebody had marked the answer: [MIRACL](https://huggingface.co/datasets/mteb/MIRACLReranking), [MLQA](https://github.com/facebookresearch/MLQA),
[Natural Questions](https://ai.google.com/research/NaturalQuestions) (also with the Spanish questions of [MKQA](https://github.com/apple/ml-mkqa)),
[QASPER](https://allenai.org/data/qasper), 51 questions of ours and 56 recorded searches. Answers that arrive with the limits of a search or a read:

| | whole words | with fragments |
|---|---|---|
| Question and page in the same language | 578 of 804 | 632 |
| Question in Spanish and page in English, or the other way round | 165 of 381 | 238 |
| The answer has none of the words of the question | 12 of 253 | 111 |
| It has half of them or more | 528 of 622 | 534 |
| The recorded searches of agents | 43 of 56 | 43 |
| Tokens per search, median | 1,292 | 1,292 |

- The fragments brought 152 answers that did not arrive before, and lost 25 that did. They lose when the words were already right and the
  fragments bring something that only looks alike: *who is the oldest person who has ever lived*.
- In 15 more languages, with 200 questions of each at most, Arabic, Finnish, German, Persian and Swahili improve, and no other changes beyond chance.
- In the recorded searches nothing changes: agents already write their searches with the words that pages use.
- A table of vectors, which compares meanings, brought more, and weighs more: [what was measured](landscape.md#measured-and-left-out).

### Is it really the page?
Servers often answer "200, all good" with something else: a bot check, a login form, a "page not found", or the menus of an app
whose content never loaded. `doubt.py` takes out the phrases those pages are made of; if no real sentence is left, the read fails
with the reason. A page that only talks about CAPTCHAs still has its own text, so it passes. One wall, Anubis, explains itself in several
paragraphs, so it is recognised by its script instead. If only menus arrived, the page says that it is a preview for subscribers, there is
little more than [the abstract of a paper](#papers), or [the content is somewhere else](#when-the-text-is-not-in-the-page), the text is returned
with a warning (`doubt` in the JSON).

On 522 real pages that were not used to write the rules, it refused or doubted 36. One of those was a good article (fixed since), and
about three bad pages still got through. [evals/trust.py](../evals/trust.py) compares this with other tools.

### When the text is not in the page
Unless you [switch the browser on](#pages-drawn-by-a-browser), JavaScript is not run, so some pages arrive without what a visitor sees. What the same HTML has is used, and the answer always says what is missing:

- **The page declares what it is about** (`declared.py`): the description of a video, the text of a post. It is returned when nothing else that can be
  read arrived, with a warning that it is only that. It has to be about this page and not about the site: the page gives its own address, or its title shares
  words with it. Home pages, logins and cookie notices do not count, and a search does not take passages from it. No visitor sees that text, so the
  warning matters: the library that cleans pages used to take it from the JSON-LD without a word, and that is switched off.
- **Little text arrived from a page with much code**: less than 600 characters in the whole page, menus included, or 1,200 if it asks for JavaScript.
- **The content is an image**, as in a comic: its `alt` and its `title` are added when it is the only one with the name of the page. A hidden transcript is
  left out, because it cannot be told apart from hidden orders for an agent.
- **The page only surrounds a PDF**: the warning gives its address. If the address that was asked for ends in `.pdf`, the PDF is read instead, with the same
  checks as any other address.

Checked on 24 December 2026 with 102 saved pages, many of them chosen because they had failed, and 1,869 from
[WCXB](https://github.com/Murrough-Foley/web-content-extraction-benchmark). 13 that were an error or only menus now bring what they declare, and none of
them brings a text about its site. Of 11 that arrived nearly empty and without a word, 8 now have a warning; the other three have little code or longer menus.
In the 927 pages of WCXB that keep their code there was no needless warning, but they were used to write the rule. The 372 kept apart come without code, so
the same piece was added to all of them: two got the warning, a shop without its products and an error page, and both deserved it.

### Is it the whole page?
The library that cleans pages takes one element for the article. When it was the wrong one, the rest was lost and nobody knew: of RFC 9110, 5,000
characters of 440,000, because one of its sections is called `content`. So the long paragraphs of the page are counted before and after. If most
are missing, the text comes from the smallest element that holds them; and if the page has few, like a list or a shop, all its text outside menus.

Measured on [WCXB](https://github.com/Murrough-Foley/web-content-extraction-benchmark), on the pages with more than 1,500 characters of marked text:

| | arrived with less than 30% of its text and no warning | less than 50% |
|---|---|---|
| 1,320 pages used to write it | 55 → 25 | 113 → 70 |
| 324 pages kept apart | 4 → 2 | 14 → 10 |

On the pages kept apart, precision and recall together (F1) stay the same, 0.90: what is recovered brings along some text that does not belong,
mostly in shops. A first version also took comments for missing text; those pages showed it, so they were looked at twice. It adds 5 ms per page. Until version 0.2.0 this
table said 437, because 139 pages of the data set are in its two groups; so did the one of forums below, by one page.

Short texts are compared too, because a list of names has no long paragraphs. When the main element of the page says at least half as much again and most
of it was dropped, all of it is returned, as plain text; or the whole page, if hardly anything had been extracted. Of the 1,497 pages used to write it, 25
changed: counting what arrives and what does not belong (F1), 21 are better, 3 worse and 1 the same. Of the 372 kept
apart, which were opened at the end, 8 changed, 5 for the better and 3 for the worse, all three with the same text as before
plus what surrounds it. In all 372, 93.8% of the text arrives instead of 92.8%, and F1 goes from 0.900 to 0.904.

A page is cut at 3 MB, and the answer says so, except when its main element had ended before the cut: what is missing is then code or a footer.

### Forums
The library that cleans pages looks for one article, so in a thread it often kept the first message and dropped the replies. In pages that
show signs of being a forum (`forum.py`), the messages are found by their number and arrive one by one with their author. Text that
arrived before and is not in them is kept.

Measured on [WCXB](https://github.com/Murrough-Foley/web-content-extraction-benchmark), 2,008 real pages with their text marked by hand. The
rule was written looking only at the first group; the last detail, keeping the earlier text, was added after seeing both:

| | text that arrives, before → now | of what arrives, how much belongs |
|---|---|---|
| 113 forum pages (development) | 74.5% → 85.5% | 78.1% → 74.5% |
| 50 forum pages (check) | 76.5% → 96.0% | 84.9% → 82.4% |
| 1,844 other pages | no change | no change |

Only the page asked for is read, not the rest of a long thread, and StackOverflow and some large forums refuse programs.

### Papers
| address given to the reader | what comes back |
|---|---|
| `arxiv.org/pdf/…` or `arxiv.org/html/…` | the whole paper |
| `arxiv.org/abs/…` | the abstract, with a warning and the address of the PDF |
| `doi.org/…`, or the page of a publisher | the paper if it is open; otherwise the abstract with a warning, or an error with the reason |

There is no separate search for papers: in six searches for a known one, the normal search had it first five times and second once. To search by author, by citations or in many archives at once, a server made for
papers is better: [some of them](landscape.md#similar-projects).

**arXiv.** The text of a PDF loses tables, formulas and exponents: 10²⁰ arrives as 1020. So `arxiv.org/pdf/…` is read from arXiv's own web
version, `arxiv.org/html/…`, which keeps them (`papers.py`). It also keeps the authors, the captions, the footnotes and the references, and
in a table every number keeps its headings. The address of the answer (`final_url`) says which one it was, and the version and date come next to the
title. When there is no web version, or it came out incomplete, the PDF is read as before. Of 16 papers taken at random from
2020 to 2026, 13 had one, with 95 to 99% of the words of the PDF; what was missing was mostly words broken by hyphens and numbers on the axes
of figures.

**An abstract is not the paper.** The page of a paper often has only the abstract and the references, and it looks fine. When there is
little more than that, the text arrives with a warning and, if the page gives it, the address of the PDF. There is also a warning when a
DOI leads to a page that never mentions it, such as a notice or a login.

The sign is less than 3,000 characters of prose, leaving out the references. So a short letter or note that is whole gets the warning too: it says
"probably".

Checked with 83 DOIs that were not used to write the rules, except that the one for pages without the usual tags was added after seeing them.
51 pages arrived. Before, 37 of them were handed over without a word; now:

| | pages |
|---|---|
| Whole papers, no warning | 10 |
| Abstract, preview or another page, with a warning | 22 |
| Short pieces that were whole, with a warning | 2 |
| Bot checks, refused | 2 |
| Abstract without a warning (it came in two languages) | 1 |

How it was done, and every DOI: [evals](../evals/README.md#papers). Many publishers refuse programs altogether (Elsevier, IEEE, ACM, Science), and that is an error with the reason. It does not look for copies elsewhere.

### Reddit and X
**Reddit is switched off.** It closed its public RSS feeds in November 2026, its normal pages turn programs away, and its `robots.txt`
excludes them from everything. So nothing is requested from `reddit.com`, `redd.it`, `redditmedia.com` or `redditstatic.com`: not the
page, not its embed version, not a copy in the Internet Archive, and not when another site redirects there. Reading one of those links
fails and says why. Snippets of its posts still arrive from the search engines, because those do not come from Reddit.
[tests/test_reddit_off.py](../tests/test_reddit_off.py) checks that no request leaves.

The reader for it is kept (`social.py`), in case Reddit lets programs in again. It uses the page Reddit publishes for embedding posts
elsewhere, and `MIGA_REDDIT=1` in `.env` switches it on, on two conditions: its `robots.txt` is asked first and has to allow it, and a single
refusal switches it off until the service is restarted. There is one request a minute at most.

| | What arrives | What does not |
|---|---|---|
| X post (experimental) | its text, author and date | replies, threads, quoted posts, media, the end of long posts |
| Reddit post or comment (off) | title, text, author, date, votes, number of replies | the replies themselves |
| Reddit community (off) | about 24 posts, long ones cut, with their address | other orders, older posts, searches |

If X refuses, it is left alone for the time it asks for, or 6 hours, and every read says so. No login, CAPTCHA or block is worked around.

## Installing and starting (`packaging/`, `miga/setup.py`, `background.py`, `agents.py`)
Everything is in `~/.miga`, or in the folder that `MIGA_HOME` says, and only its owner can look into it.

- **What it downloads, and from whom:** a list of packages and Miga itself from this repository's releases; [uv](https://docs.astral.sh/uv/) from its authors, which brings Python and
  is deleted at the end; the packages from PyPI, already built, and only if each one has the digest written in that list; and SearXNG, [as told above](#searxng-migasearxngpy).
- **What it writes outside its folder:** what starts it with your session (a systemd service of your user, a LaunchAgent, or an entry in your `Run` key on Windows), and the
  settings of the agents that you ask to connect. It needs no administrator, and leaves alone the PATH and the Python that you had.
- **If it falls, it is opened again:** by systemd or launchd and, on Windows or a Linux without systemd, by a small process of ours.
- **An update cannot leave you without it.** Each version has a folder of its own. The new one is started first at another address, with its SearXNG, while the old one goes on
  working. Only if it answers does it take its place, and if something fails after that, the old one is put back.
- **It keeps only what it uses:** part of what comes with Python is for drawing windows, building programs or installing packages, and is deleted.
- **What happens on each system is tested** with every change: the same program installs it on six kinds of machine, searches, reads, kills it, updates it, gives it an update that
  does not work, uninstalls it, and looks at what is left ([installed.py](../tests/installed.py)).

## At rest
An agent searches now and then, so the service spends nearly all its time waiting. With nobody asking, it uses 0.08% of one processor core and about 120 MB of memory, or 42 MB
once it has closed SearXNG ([measured on Linux](../evals/README.md#memory-and-processor)). In Docker, both containers together use 0.16%, and before this was looked into, 1%.
Percentages of one core in Docker, medians of windows of 10 minutes:

| | just started: before → now | after 12 pages and 4 searches |
|---|---|---|
| Miga's server | 0.34 → 0.05 | 0.32 → 0.04 |
| SearXNG | 0.35 → 0.10 | 0.67 → 0.12 |

- **The server sleeps until somebody asks.** Uvicorn, the HTTP server, woke up ten times a second to see whether it had to stop. Now it is told.
- **SearXNG wakes up twice a second.** Its network library keeps a timer of a tenth of a second for each engine it has asked, and one more after each connection that
  failed, until it restarts: after 20 refused connections it used 2.6% of a core doing nothing. No setting turns that off, but Linux can be told that the timers of a program
  may be up to half a second late, and then they fire together. An answer that arrives does not wait: 1,144 searches against fake engines took the same with and without it.
  Giving up on an engine that hangs does, so its limit is 3.75 s to end up, on average, at the 4 s of before.
- **Docker checks each container every 80 seconds.** Starting a process inside a container costs some 40 ms whatever it does, and now that is all that the server uses and
  almost half of what SearXNG does. A single check decides, with 25 s to answer: a SearXNG that hangs is noticed after 65 s on average (30 to 100). With one every 30 s that had to
  fail three times, it was 90 (77 to 103).

## Security
A model that reads text from the internet chooses the URLs, so:
- It only connects to public addresses, checked on the connection itself and on every redirect. Never `localhost` or the
  home network.
- Requests with an unknown `Host` or `Origin` are rejected, so that a page open in your browser cannot use the service.
- What parses pages [gives up its permissions](#if-a-page-takes-over-what-reads-it) before it receives one. The container, if there is one, runs unprivileged,
  read-only and with a memory limit.
- Everything returned is marked as untrusted content. That helps the agent, but it does **not eliminate** prompt injection.
- There is no password. By default only this machine can reach it.

### If a page takes over what reads it
Pages and PDFs are parsed by code written in C (`lxml`, among others), and a hole in it could let a page run code of its own. Without Docker that code would have
your permissions. So each process that parses gives up, before its first page, what it does not need (`miga/jail.py`). It asks for no administrator, and it cannot be undone.

| It could... | Linux | macOS | Windows | only a container, as in 0.2.0 |
|---|---|---|---|---|
| read your files, or see your screen | no | no | **yes** | no, but it could read the cache |
| write, change or delete them | no | no | no (1) | no, but it could change the cache |
| use the network, your home's included | no | no | **yes** (2) | **yes** |
| start programs | no | no | no | only those in the container |
| reach into other programs | no | no | no | only Miga |

1. Except where Windows keeps no permissions, such as a USB stick in FAT, or in folders shared over the network.
2. So there, a page like that could read a file and send it: for your files, a container is safer.

- **How.** On Linux, Landlock leaves only the folders of Python and its packages in sight, and a filter allows fewer than 70 of its 386 system calls; none of them opens
  a connection or starts a program. On macOS it is the sandbox that browsers use. On Windows, the lowest integrity level, that of the pages in Chrome, with no
  privileges and a limit of one process. With Docker, a process has the two things, the container and this.
- **What is left, on every system.** It could lie about the pages it reads until it is replaced, after 40 at most. It could see what Miga was started with, such as
  environment variables, and learn whether a file exists if it guesses its name. And a hole in the system itself could get it out.
- **What is not closed in.** The service, which downloads the pages and writes the cache, and SearXNG. In a container they are; without one they have your permissions.
  SearXNG only reads the answers of four search engines, but it needs the network, notes on the disk and the names of the internet, which each system looks up in its own way.
  A permission too few there would look like engines that fail, and searches would stop for a reason nobody could see.
- **If the system does not have one of the parts, pages are read all the same**, and Miga says so: a line in its log, another in its home page, and `parsers` in `/health`, with what
  could be done and why. It happens on Linux before 5.13, or where Landlock was left out, as in Raspberry Pi OS: there it could read files, and nothing else.
- **What it costs.** 3 ms each time a process opens, while the page downloads, and 2 or 3 MB in all. Parsing takes the same. On Linux, 4,019 pages and PDFs gave the
  same text with it and without it, byte by byte: real ones, in 28 encodings, encrypted, damaged and very long.

`python -m evals.processes` tries it from inside on your computer, and `tests/test_jail.py` on the three systems.

### Pages drawn by a browser
Some pages come empty and a program inside them, in JavaScript, writes what a visitor sees. To read them, that program has to run, and nobody has vetted it. So it is off until you ask,
it is not available in Docker, and Miga does not run it itself: the browser does, which is made for that.

- **It is not your window.** It opens another process of the Chrome, Edge or Brave that you have, without a window, and with an empty profile that is deleted: it has none of your
  sessions, passwords, history or extensions, and of your environment variables it gets only the few it needs to start. It keeps its sandbox. One page at a time, each one apart from the others, and it closes
  after 30 seconds without use.
- **It has no network.** Each file that the page asks for is requested from Miga, which downloads it with the same rules as any page: only public addresses, checked on the connection, and nothing
  from Reddit. A test tries to get out to the computer and its network in some twenty ways, WebRTC, WebSockets and names that change address among them, and none arrives. Images, video, fonts,
  frames, counters of visits and checks for humans are not downloaded. Nor can it open your mail program, or any other.
- **Its name does not change address** while the page is open, so that it cannot be a site first and something in your house later.
- **It has limits:** 12 seconds, 30 MB downloaded, 60 MB sent, 1,000 files and, on Linux, 1.5 GB of memory for each process. Pages made to go over them were left, and the next one was read. While it draws
  it takes 300 to 600 MB.
- **It does not pretend to be a person.** It says that it is a program. A site that refuses programs refuses it too, and it does not solve checks for humans.
- **What is left.** A page that knew of a hole in the browser could get out of it, as when you visit it yourself. Browsers close them every few weeks, so keep yours up to date:
  `miga browser` warns when it is more than 90 days old.

If little text comes even so, the answer says that it may not be the whole page. [What it gets, with 80 pages](../evals/README.md#pages-that-need-javascript).

**Privacy.** There are no accounts or keys, but searches are not anonymous: the search engines and the sites it reads see your
IP address, like with a browser. Searches and pages stay on your disk until they expire; `~/.miga/bin/miga uninstall` deletes
them.

## HTTP API
| | |
|---|---|
| `GET /search?q=` | Same JSON as SearXNG for general web search. Optional: `limit`, `language`, `time_range` (day, week, month, year), `pageno`, `engines`, `passages=N` (reads N of the first pages, 10 at most, and adds `passages` to each result, in the order of the page, with `repeated: true` when they already say all that `content` does). `note` is what the agent should know about the results as a whole |
| `GET /passages?q=` | The same, with `passages=6` and everything inside `content`, warnings included: for [programs that read nothing else](connect.md#anything-that-takes-a-searxng-address) |
| `GET /read?url=` | `doubt` says when the page may not be complete, or not the one that was asked for. Optional: `query`, `max_chars` (12000, or 8000 with a `query`), `offset` (continue where it stopped: `next_offset`), `fresh=1` |
| `POST /read` | `{"urls": [...]}`, up to 10 at once |
| `/mcp` | Tools `web_search` and `web_read` (streamable HTTP) |
| `POST /v2/scrape`, `/v2/search` (and `/v1`) | For programs written for Firecrawl: Markdown only; any key ([more](connect.md#anything-that-takes-a-firecrawl-address)) |
| `GET /health` | 503 when it can no longer search; details per engine. `parsers` tells what the processes that parse pages [cannot do](#if-a-page-takes-over-what-reads-it), and what they could |
| `GET /` | The same for people, and the addresses to give to an agent. With `q=` it searches, like SearXNG |

Not supported from SearXNG's API: HTML output and categories other than `general` (images, news, videos...). Both return 400.
