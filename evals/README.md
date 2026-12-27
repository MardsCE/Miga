# evals

Five tests, from cheapest to most complete, a check of how [papers](#papers) arrive and another of [which passages](#choosing-the-passages) are chosen. None needs a paid API: the model that answers and the one that grades can be local.

**Do the failures that kept coming back stay away?** Blocked engines, CAPTCHAs, empty answers and long waits, [set up again as they happened](#failures-that-came-back).
Needs nothing but the code; no search engine or real site takes part:
```bash
uv run evals/failures.py run
```

**Does a tool pass off something else as the page?** Needs only Docker; no search engine or real site takes part:
```bash
evals/trust.py up && evals/trust.py run && evals/trust.py score -v; evals/trust.py down
```
The pages are in `trust_pages.py`, each with the facts that must arrive. 51 invented pages, 22 December 2026:

| | Not the page, handed over as if it were (of 25) | Incomplete, unannounced (of 3) | Good page, facts lost (of 23) | Good page, refused or doubted (of 23) |
|---|---|---|---|---|
| Miga | 0 | 0 | 0 | 0 |
| [wigolo](https://github.com/KnockOutEZ/wigolo) 0.4.0 | 1 | 1 | 7 | 4 |
| [TinySearch](https://github.com/TinySuiteHQ/TinySearch) 0.7.6 | 21 | 3 | 1 | 0 |

We wrote the pages and corrected our reader with them (before that it handed over 16 of the 25), so the zeros only show that the check works. The
next test, with real pages, is the one to look at.

**What does each service cost, and does it bring the answer?** Needs Docker on Linux and [uv](https://docs.astral.sh/uv/). `rivals.sh` builds the image of wigolo with Chrome:
```bash
evals/rivals.sh && evals/rivals.sh remove
evals/cost.py weight && evals/cost.py search 40 && evals/cost.py score
```

**What do the processes that parse pages cost on this computer?** In time and in memory, on Linux, macOS or Windows, with invented pages:
```bash
uv run python -m evals.processes
```

**Is the answer in what a search brings, and do agents answer better with it?**

```bash
# once: the harness's dependencies, in a venv of this repo (its clone is not modified)
git clone https://github.com/brave/brave-search-evals evals/.harness && git -C evals/.harness checkout e4b396f
UV_PROJECT_ENVIRONMENT=$PWD/evals/.venv uv sync --locked --no-install-project --project evals/.harness
uv pip install --python evals/.venv/bin/python ddgs==9.16.1
cp evals/.env.example evals/.env                       # which local model answers and grades
evals/rivals.sh                                        # the rivals, each in its own container

python3 evals/probe.py -n 30                           # is the answer in the snippets? No model needed
python3 evals/probe.py --base http://127.0.0.1:18995 --engines a,b    # each engine of a SearXNG on its own

HELD_OUT=50 evals/compare.sh frames TAG 100            # several steps: the model searches as often as it wants
evals/compare.sh seal TAG 50 --subset seal-hard        # questions whose search results contradict each other
evals/compare.sh simpleqa_verified TAG 60              # single facts: one search per question
VARIANTS="miga ddgs" evals/compare.sh ...      # only some
python3 evals/table.py frames TAG                      # scores, intervals, paired comparison and failed searches
```

The service caches for 24 h: repeating a sample measures the model, not the search engines.

## How to read the numbers
- **Held-out questions.** The code was developed looking at the first sample of each benchmark. `HELD_OUT=50` skips it.
- **Leaks.** Yandex indexes the datasets themselves. Pages whose URL names a benchmark, or that copy one of its questions, are
  removed for every variant; otherwise the score would be inflated.
- **One IP address.** The variants run one after another, rivals first and with a pause between them. Even so, what one
  spends can affect the next.
- **One day, one network.** Search engines treat each connection differently.
- **Reasoning is off.** If the model server does not separate the reasoning (`--reasoning-parser` in vLLM) it ends up glued to
  the answer and the grade is unreadable: it happened with 57 of 60 in the first run.
- **Do not compare with published percentages:** different model, different judge, different sample.

## Failures that came back
Each folder of [failures/](failures) is one failure seen while Miga was written and used, with where and how often. The service is the real one. Only what surrounds it is played by a
small server: what each engine answers, in the words and with the times of SearXNG, and the pages. 24 December 2026, and 0.4.0 two days later:

| | 0.1.0 | 0.2.0 | 0.3.0 | 0.4.0 |
|---|---|---|---|---|
| `all-engines-blocked`: time out, CAPTCHA, too many requests, and one that gives nothing without saying why | ✓ | ✓ | ✓ | ✓ |
| `nothing-matched`: the engines work and there is nothing to find | ✓ | ✓ | ✓ | ✓ |
| `asked-too-often`: a CAPTCHA at the second search in a row | ✓ | ✓ | ✓ | ✓ |
| `blocked-before-restart` | ✓ | ✓ | ✓ | ✓ |
| `only-junk`: the only engine that answers brings something else | ✓ | ✓ | ✓ | ✓ |
| `pages-behind-a-bot-check` | ✓ | ✓ | ✓ | ✓ |
| `site-with-a-path`: `site:` with a path finds nothing | ✓ | ✓ | ✓ | ✓ |
| `yahoo-decoys`: an engine blocks by answering some other search | ✗ | ✓ | ✓ | ✓ |
| `yandex-hangs`: every search waits for the slowest engine | ✗ | ✓ | ✓ | ✓ |
| `slow-page`: every search waits for the slowest page | ✗ | ✓ | ✓ | ✓ |
| `network-back`: the connection is back and the engines are still resting | ✗ | ✓ | ✓ | ✓ |
| `one-engine-found-little` | ✗ | ✓ | ✓ | ✓ |
| `hung-engine-in-a-burst`: 9 searches at once with an engine that hangs | ✓ | ✗ | ✗ | ✓ |

In the last one, 2 of the 9 searches ended as an outage although another engine worked. 0.4.0 corrected it. The ones that pass in every version were also run on copies of the code broken
on purpose, and there each of them fails.

**With a model in front.** Seven of them also say what an agent has to do: tell that searching did not work, not make up a date, try again. It gets the case's system prompt, tools,
skills and previous messages. `silent-empties` repeats the runs of FRAMES that were recorded, with the same questions, prompt, tool
and empty answers. This part needs the harness, as below:
```bash
evals/agent.sh failures TAG 0 miga                     # all of them; add --context-window N if the server does not tell how much it can hold
evals/agent.sh failures TAG 0 searxng                  # silent-empties with nothing between the agent and SearXNG, which is how it failed
CASES="only-junk" evals/agent.sh failures TAG 0 miga   # some of them
python3 evals/table.py failures TAG
```
No real model has been through them yet, only two scripted ones: one that repeats what the tools say, which passes, and one that makes up a date, which fails.

**To change a case or add one,** edit its `case.toml`, or copy the folder. [common.toml](failures/common.toml) explains every key, and has the engines and pages that work, so a case only says
what is different. Next to it can go `system.md`, `tools.json`, `skills/NAME/SKILL.md` and `messages.json`, the conversation until the point where it went wrong.
```bash
uv run evals/failures.py run only-junk -v              # one case, with what it answered
uv run evals/failures.py serve only-junk               # leave it open, and connect any agent to the address it gives
uv run evals/failures.py run --tag old --code FOLDER   # another version of the code: git archive v0.1.0 | tar -x -C FOLDER
uv run evals/failures.py table old new                 # side by side
```
What to know before trusting it:
- **What fails is what SearXNG says,** not the engines. If one of them changes its pages, or SearXNG its way of asking, nothing here will notice.
- The first searches after installing without Docker, which took 6 to 14 s on a busy disk, are not here: that happened inside SearXNG. `tests/test_searxng.py` looks after it.
- The engines of the cases do always the same. The real ones do not, and a case that passes says that this failure is not back, not that searching works.
- The answers of the agents are graded with expressions, which can be wrong with words that nobody thought of. They are in the results, to read them.

## Results
**100 real pages** (22 December 2026, code of commit `9aee10c`). The rules were written down before opening any page:

- **Sample:** 50 stories of Hacker News from the last 12 months with more than 5 points, and one outside link from each of 30 English and 20 Spanish
  Wikipedia articles, all drawn at random. Left out beforehand: Reddit, copies such as archive.org, Wikimedia's own sites, images, and links that
  are searches in a search engine. Dead links stayed in.
- **Readers:** Miga; wigolo 0.4.0 with its browser and Chrome; OpenClaw 2026.12.18's `web_fetch` with no paid provider. All with their default
  settings, once per page, at the same time and from the same home connection. A normal Chrome opened the pages too, to know what a person sees.
- **Judges:** two AI agents, 50 pages each, that saw the texts as A, B and C in a random order, without the tools' names or warnings. They labelled
  each one CONTENT, PART or NOT the page.

| | Not the page, handed over with no warning (of 100) | Good page lost: error, warning, or something else (of 72) | Seconds for all, 4 at a time |
|---|---|---|---|
| Miga | 7 | 15 | 20 |
| wigolo | 11 | 13 | 120 |
| OpenClaw `web_fetch` | 12 | 20 | 50 |

Every verdict is in [real_pages.json](real_pages.json). What to know before quoting this:
- **It is one sample on one day.** Between Miga and wigolo, 3 pages fooled only the first and 7 only the second; a difference like that appears by
  chance about one time in three (sign test, p = 0.34).
- **One rule was corrected afterwards.** As written, any warning on a good page counted as losing it, and Miga's "there is more text, ask for
  the next part" was one: that made 29 lost pages instead of 15.
- We wrote Miga and designed the test.
- It is about reading, not about searching or about better answers. That has not been measured with this version yet.

### Memory and processor
23 and 24 December 2026, on a desktop with Linux and 56 threads. Every tool got the same 12 pages and 4 searches with the text of the pages, over MCP, three times, each
time started anew. Miga's figures include its SearXNG. Medians, with the lowest and highest of the three rounds:

| | Miga 0.3.0 | Miga 0.2.0, in Docker | wigolo 0.4.0 | TinySearch 0.7.6 |
|---|---|---|---|---|
| Download | 123 MB | 176 MB | 746 MB (461 without the browser) | 417 MB |
| Memory just started | 128 MB (128–187) | 167 MB (164–169) | 173 MB (170–189) | 89 MB (69–173) |
| Highest | 270 MB (256–273) | 320 MB (320–329) | 1,624 MB (1,441–1,977) | 1,365 MB (650–1,517) |
| 1 minute after working | 149 MB (147–150) | 201 MB (195–203) | 932 MB (894–1,102) | 1,235 MB (475–1,454) |
| 5 minutes after | 149 MB (147–150) | 201 MB (194–204) | 788 MB (719–952) | 967 MB (230–1,080) |
| 17 minutes after | 87 MB (86–87) | not measured | not measured | not measured |
| Processor time, 12 pages | 6 s (6–7) | 8 s (8–9) | 341 s (298–352) | 65 s (58–67) |
| Processor time, 4 searches | 3.5 s (2.5–3.7) | 5 s | 67 s (60–86) | 146 s (10–180) |
| Processor at rest, of one core | 0.08% (0.06–0.08) | 1.2% (0.9–1.4) | 0.1% | 24% |

`evals/cost.py weight` repeats it. What to know before quoting this:
- **The first column is from the day after the others,** 24 December, and without Docker, which is how Miga is installed now. The other two tools ran in containers, and were
  not measured again. How much of their memory is due to the container was not measured either.
- After 15 minutes without searches Miga closes its SearXNG, and the next search starts it again. That is why it goes down to 87 MB.
- **Miga 0.5.0 takes less,** measured apart on 26 December 2026, on the same computer, with the same 12 pages and one or two searches: 94 MB just started, against 138 of 0.4.0 at
  the same time; 109 and 120 one minute after working, against 154; and 42 after 17 minutes. One round for each figure, so the table keeps those that have three.
- **In Docker, Miga 0.3.0 at rest uses 0.16% of one core (0.16–0.18),** after correcting [what woke it up](../docs/how-it-works.md#at-rest). That was measured apart: the version
  before and the one after ran side by side, two copies of each, with 12 local pages and 4 searches against fake engines, and then three windows of 10 minutes in
  which nobody asked for anything. Before, 0.95 to 1.05%.
- In one of the rounds only 1 of TinySearch's 4 searches brought any text, and that is where its lowest figures come from.
- **The others do more with it.** wigolo and TinySearch run an embedding model on what they read, and a browser for the pages that need one. Miga counts
  words and opens no browser, so there are pages that it cannot read and they can.
- Both ran with their default settings, except that wigolo's image had Chrome added: without it, it found almost nothing on this network.
- wigolo publishes [its own figures](https://github.com/KnockOutEZ/wigolo/blob/main/docs/measurements.md#runtime-memory-and-timing) for version 0.3.4, on a Mac: up to 1,593 MB
  in a search, and 714 MB more in its browser.

### Searching, against wigolo
23 December 2026. The same questions of SimpleQA Verified to both, over MCP, one search per question and 12 seconds between searches, in random order. wigolo ran
two ways: reading 3 pages, its maximum, and as it comes, which opens none. Its cache was skipped, and Miga had none.

There were five rounds, with new questions each time that had not been used while writing the code:

| | | Answer in the text | Failed | Seconds: median | 9 of 10 under | Tokens: median |
|---|---|---|---|---|---|---|
| **1st**, 40 questions | Miga | 19 | 9 | 2.5 | 14.1 | 1,356 |
| | wigolo, reading 3 pages | 21 | 7 | 3.8 | 4.0 | 3,357 |
| | wigolo, as it comes | 21 | 8 | 0.9 | 2.6 | 1,786 |
| **2nd**, 40 questions | Miga | 38 | 0 | 3.0 | 5.3 | 1,505 |
| | wigolo, reading 3 pages | 29 | 4 | 3.8 | 4.4 | 3,417 |
| | wigolo, as it comes | 27 | 4 | 0.9 | 2.6 | 1,804 |
| **3rd**, 37 questions | Miga | 28 | 0 | 2.3 | 3.2 | 1,603 |
| | wigolo, reading 3 pages | 21 | 3 | 3.8 | 4.5 | 3,377 |
| | wigolo, as it comes | 20 | 4 | 0.9 | 1.8 | 1,797 |
| **4th**, 27 questions | Miga | 23 | 0 | 1.7 | 2.2 | 1,530 |
| | Miga of the 3rd round | 25 | 0 | 2.0 | 2.8 | 1,534 |
| | Miga, opening no page | 24 | 0 | 0.9 | 1.6 | 811 |
| | wigolo, reading 3 pages | 20 | 1 | 3.9 | 4.1 | 3,408 |
| | wigolo, as it comes | 19 | 1 | 0.9 | 1.2 | 1,820 |
| **5th**, 30 questions | Miga | 25 | 0 | 1.8 | 2.4 | 1,586 |
| | Miga of the 3rd round | 26 | 0 | 2.0 | 3.2 | 1,630 |
| | Miga, opening no page | 24 | 0 | 0.9 | 2.0 | 784 |
| | wigolo, reading 3 pages | 20 | 5 | 3.9 | 5.5 | 3,222 |
| | wigolo, as it comes | 17 | 5 | 0.9 | 2.8 | 1,785 |

- **Between rounds we corrected Miga.** After the first, it learned to notice the engines that block by answering something else, which had made it lose the one
  that worked. After the second, it stopped asking Yandex over HTTP/3, where searches hung at times. After the third, it
  stopped waiting for [the slowest engine and the slowest pages](../docs/how-it-works.md). After the fourth, it asks another engine when only one answered and found little, and
  recovers sooner when the network comes back. The 5th round is the code as it is now.
- **Faster than before, and maybe a little worse at finding.** In the 57 questions of the last two rounds the new code was faster in 44 (p < 0.001), and 9 of 10 searches took under
  2.2 s instead of 3.2. It found 48 answers and the old one 51: all 3 of the difference were found only by the old one, which can be chance (p = 0.25). In two of them the new one had a single
  engine at hand; here it had two searches to do for each one of the old one, and so its engines were resting more often.
- **In the 4th, the computer lost its connection** during three questions, which failed for everyone and are left out. We had planned 30.
- **In the 3rd,** against wigolo reading pages, 8 answers were only in Miga's text and 1 only in wigolo's (sign test, p = 0.04); against wigolo as it comes, 9 and
  1 (p = 0.02).
- **In the 5th,** against wigolo reading pages, 7 answers were only in Miga's text and 2 only in wigolo's (p = 0.18); against wigolo as it comes, 9 and 1 (p = 0.02).
- **As it comes, wigolo is faster than Miga reading pages:** it opens none. Miga can do that too (`read_pages: false`), and then both take the same, 0.9 s. In the 1st round it brought fewer
  answers that way, 13 against 21; in the last two, 48 against 36, and 13 were only in Miga's text and 1 only in wigolo's (p = 0.002).
- The tool definitions, which every conversation pays for, take 393 tokens in Miga and 9,328 in wigolo, which has ten tools instead of two.

Seconds, tokens and answers of each question: [cost.json](cost.json). `evals/cost.py search` repeats it with others. What to know before quoting this:
- **One connection, on a day of heavy testing.** Yahoo and Brave were blocking Miga, and Bing often answered wigolo with something else. Elsewhere, or on another day,
  either could do better.
- "The answer in the text" looks for the reference answer letter by letter. A year may be there by chance, and an answer written another way does not count. It does not say
  that an agent would answer better.
- The questions ask for a single fact, in English. We wrote Miga and designed the test.

### Papers
Does it say so when what arrived is not the paper? 23 December 2026. Two samples of DOIs: 45 journal articles since 1990, drawn at random by Crossref,
and 38 open-access articles since 2010, drawn at random by OpenAlex. Each page was downloaded once, and the reader's code before and after the change
was run on the same downloads.

| of 83 | |
|---|---|
| Not read, and it said why: the site turned the program away or failed, the page needs JavaScript, or a bot check | 48 |
| Whole papers, no warning | 10 |
| Abstracts, previews or other pages, with a warning (before: none had one) | 22 |
| Whole but very short pieces, with a warning | 2 |
| An abstract, no warning | 1 |

Each one is in [papers.json](papers.json). What to know before quoting this:
- **We judged the pages ourselves,** knowing what the reader had said of each.
- The rules were written looking at 25 other pages. One was added after seeing this sample: pages reached by a DOI are also checked when they do
  not carry the tags that publishers write for Google Scholar. It accounts for 5 of the 22 and one of the 2.
- 10 whole papers are few to say how often a good one gets a warning it does not deserve.

The arXiv part compared the words of five letters or more in the PDF with those in the web version, in 16 papers drawn at random (2003.08618, 2106.01420,
2202.01991, 2211.01961, 2305.02227, 2310.03040, 2401.04787, 2404.08708, 2408.00751, 2412.05883, 2503.01045, 2506.05211, 2510.08621, 2602.00944,
2605.01546, 2609.08363). Three had no web version; in the other 13, 95 to 99% of the words were there.

### Choosing the passages
Whether what Miga sends of a page has the answer, choosing by whole words only and as it does now. No search engine takes part; the first time it
downloads the pages and the data sets:
```bash
uv run --with pyarrow evals/passages.py --langs es,en,de
```
It is the short version of the comparison in [how-it-works.md](../docs/how-it-works.md#when-the-page-says-it-in-other-words), with a part of its questions. 24 December 2026:

| answers that arrive | of | whole words | with fragments |
|---|---|---|---|
| Ours, another language than the page | 53 | 4 | 12 |
| The same, with the right page alone | 53 | 5 | 27 |
| Ours, same language | 30 | 13 | 16 |
| The same, with the right page alone | 30 | 15 | 21 |
| MIRACL, Spanish | 177 | 118 | 121 |
| MIRACL, English | 172 | 111 | 114 |

- [passages.json](passages.json) has our 83 questions, written before trying any way of choosing and meant to avoid the words of the page, so they
  are harder than usual. They show where each way breaks, not how often that happens in real use.
- The answer arriving is not the agent answering well. That was not tested.

### Pages that need JavaScript
What [`miga browser on`](../docs/how-it-works.md#pages-drawn-by-a-browser) changes. 27 December 2026, with Chrome 138 on a desktop with Linux. Each page was read twice, without the browser
and with it. A model (Qwen4-35B) said whether what the address is about had arrived, with nothing but the address and the text, and without knowing which way it was:

| | 54 pages, without | with | 26 fresh pages, without | with |
|---|---|---|---|---|
| what the page is about | 7 | **35** | 8 | **16** |
| an error that says why | 28 | 12 | 15 | 7 |
| something else, with a warning | 13 | 5 | 2 | 0 |
| something else, and no warning | 6 | 2 | 1 | 3 |

What to know before quoting this:
- **The pages are of the kind that needs a browser,** in English and Spanish. It is not what happens with any page: of [100 drawn at random](real_pages.json), it was opened for 14. In
  none of them did less text arrive than before, in 7 it was at least twice as much, and it took from 3 to 17 seconds.
- **The 54 had been used to adjust the rules.** The 26 fresh ones were written down before reading any, so theirs is the fairer figure, and they are few.
- **Of the 19 errors that remain, 12 are of sites that refuse programs,** with a browser or without it. Miga does not insist.
- **It was done twice,** before and after correcting the browser, and both times what 51 of the 80 pages are about arrived. Not the same ones: a slow page may come one time and not the next.
- A page that was drawn took 6 seconds, median, and one in ten 11 or more, with the computer busy with other things. The browser took from 290 to 480 MB in five of them.
- We chose the pages, and a model can be wrong when it judges. Every verdict is in [javascript_pages.json](javascript_pages.json).

To repeat it, with the address of a model in `evals/.env`; what each site answers changes from day to day:
```bash
for part in 1 2 3 4; do uv run evals/javascript.py read $part/4; done
uv run evals/javascript.py judge
```
