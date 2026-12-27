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
evals/cost.py weight                                           # memory and processor
evals/cost.py search 30 60 && evals/cost.py answer             # 30 questions, after the first 60, which are used
evals/cost.py score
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
27 December 2026, from 1:04 to 2:11, on a desktop with Linux and 56 threads. Every tool got the same 12 pages and 4 searches with the text of the pages, over MCP, three times, each
time started anew, and the three at the same time. Miga's figures include its SearXNG. Medians, with the lowest and highest of the three rounds:

| | Miga 0.5.0 | wigolo 0.4.0 | TinySearch 0.7.6 |
|---|---|---|---|
| Download | some 120 MB | 746 MB (461 without the browser) | 417 MB |
| Memory, one minute after starting | 151 MB (133–154) | 170 MB (169–171) | 136 MB (69–168) |
| Highest | 237 MB (237–252) | 1,702 MB (1,583–1,845) | 1,229 MB (1,036–1,585) |
| 1 minute after working | 105 MB (104–111) | 942 MB (935–976) | 1,087 MB (600–1,440) |
| 5 minutes after | 104 MB (104–111) | 782 MB (726–824) | 896 MB (422–1,051) |
| 17 minutes after | 42 MB (42–43) | 782 MB (723–824) | 896 MB (422–1,126) |
| Processor time, 12 pages | 6 s (6–7) | 427 s (425–473) | 62 s (58–78) |
| Processor time, 4 searches | 4 s (2–5) | 77 s (66–82) | 104 s (45–222) |
| Processor at rest, of one core | 0.05% (0.05–0.06) | 0.02% (0.01–0.02) | 21% (20–24) |
| Pages that arrived, of 12 | 11 (10–11) | 11 | 12 |
| Searches that brought text, of 4 | 4 | 4 (3–4) | 1 (1–2) |

`evals/cost.py weight` repeats it. What to know before quoting this:
- **The others do more with it.** wigolo and TinySearch run an embedding model on what they read, and a browser for the pages that need one. Miga counts
  words and opens no browser, so there are pages that it cannot read and they can.
- **They ran in containers, and Miga did not,** which is how it is installed. How much of their memory is due to the container was not measured.
- **The computer was busy with other things,** the same for the three, which makes any work take somewhat more processor. wigolo's 12 pages were 341 s four days before.
- **Most of TinySearch's searches brought nothing,** so its figures for searching are of a tool that is trying, and not of one that finds.
- Each one ran with its own settings, except that wigolo's image had Chrome added, since without it it found almost nothing on this network, and that its models were downloaded
  beforehand, as `wigolo init` does.
- Miga gives back what it used to start a few seconds after that first minute: from then on it takes 91 MB until somebody asks. After 15 minutes without searches it closes its SearXNG, and the
  next search starts it again. That is why it goes down to 42.
- **Before:** on 23 and 24 December, with the same work, Miga 0.3.0 got to 270 MB and stayed at 149, and Miga 0.2.0, in Docker, 320 and 201. wigolo got to 1,624 and stayed at 788, and
  TinySearch 1,365 and 967. Every round is in [cost.json](cost.json).
- **In Docker, Miga 0.3.0 at rest uses 0.16% of one core (0.16–0.18),** after correcting [what woke it up](../docs/how-it-works.md#at-rest). That was measured apart: the version
  before and the one after ran side by side, two copies of each, with 12 local pages and 4 searches against fake engines, and then three windows of 10 minutes in
  which nobody asked for anything. Before, 0.95 to 1.05%.
- wigolo publishes [its own figures](https://github.com/KnockOutEZ/wigolo/blob/main/docs/measurements.md#runtime-memory-and-timing) for version 0.3.4, on a Mac: up to 1,593 MB
  in a search, and 714 MB more in its browser.

### Searching, against wigolo
26 December 2026, from 22:30 to 0:30, Miga 0.5.0 and wigolo 0.4.0. The same 60 questions to both, over MCP, one search per question with the question as it is, 12 seconds between
searches, in random order. Two ways each, so that the search engines saw as much of one as of the other:

| 60 questions | Right | Wrong | "I don't know" | Failed searches | The answer was in the text | Seconds: median | 9 of 10 under | Tokens: median |
|---|---|---|---|---|---|---|---|---|
| Miga, as it comes: up to 6 pages | 46 | 4 | 10 | 0 | 47 | 1.6 | 2.8 | 1,502 |
| wigolo, at its best: `search_depth: deep`, `read: 3` | 35 | 3 | 22 | 9 | 38 | 8.5 | 10.1 | 4,140 |
| Miga, opening no page | 42 | 4 | 14 | 0 | 41 | 0.8 | 1.4 | 773 |
| wigolo, as it comes: opens none | 37 | 1 | 22 | 10 | 32 | 0.9 | 2.4 | 1,789 |

| Questions that were answered right | only with the first | only with the second | By chance (sign test) |
|---|---|---|---|
| **Miga as it comes, wigolo at its best** | 17 | 6 | p = 0.035 |
| Miga as it comes, wigolo as it comes | 16 | 7 | p = 0.09 |
| Miga opening no page, wigolo as it comes | 11 | 6 | p = 0.33 |
| wigolo at its best, wigolo as it comes | 1 | 3 | p = 0.62 |

**How it was done.** The questions, the comparison that counts (the one in bold) and how to grade were written down before asking anything.
- **The questions are new.** All 1,000 of SimpleQA Verified had been used at some point while writing Miga, so these come from the first SimpleQA, of 4,326: drawn at random, without those that
  resemble one of the thousand. Seven of the first ones had appeared in another study of ours, and were left out.
- **What counts is whether a model answers right with only the text that the search brought.** Qwen4-35B-A3B answered, told to say "I don't know" if the text did not say it. Another
  model, Muse Glimmer 1.5, graded with SimpleQA's own instructions, without being told which tool it was. The 18 answers in which it did not agree with a comparison letter by letter, and
  the 12 that it graded as wrong, were read by a third model, also without knowing. It changed nothing, and gave the one grade that was missing (right, for Miga opening no page).
- **wigolo had the models that its own `init` installs,** and was also asked with `deep`, which its authors recommend for the searches that matter. In the earlier rounds it had neither.
- **Pages that publish the questions were taken out for both.** In 30 of Miga's 120 replies there was one, and in 6 of wigolo's: Yandex finds many copies of the benchmark. We looked for what
  could be left of them in the answers graded as right, and found none.
- **Neither had anything saved,** and both kept their files in memory, because the disk of the computer was busy with other work. They were started anew halfway, after a pause of 45 minutes.

**What to know before quoting this:**
- **The difference is in the searches that fail.** wigolo turned down what its engines gave it, because it had nothing to do with the question, and said so: 9 times at its best. Miga had the
  right answer to those 9. In the other 51 they tie, 37 and 35. Against wigolo as it comes, in the 50 where it did not fail, 37 and 37.
- **It depends on the connection.** Of the 112 times that wigolo asked Bing the ordinary way, 109 brought something else, so it was left with DuckDuckGo. Miga got nothing from Yahoo or Brave, and was
  left with Yandex and DuckDuckGo. Elsewhere, or on another day, either could do better.
- **At its best wigolo did not do better than as it comes,** only slower. In a first search it also loads its models, which took 37 s and is not counted.
- One night, one computer, questions in English about a single fact, some of them with an answer that is debatable. We wrote Miga and designed the test.
- **It is about searching once.** wigolo also opens a browser when a page needs it, goes through whole sites and gathers material about a subject. None of that was measured.
- The tool definitions, which many agents load in every conversation, take 358 tokens in Miga and 8,539 in wigolo, which has ten tools instead of two.

Every question, with its seconds, tokens and grade: [cost.json](cost.json). `evals/cost.py search` and `answer` repeat it with others.

#### The five rounds before
23 December 2026, while the search was being written. They are here because they tell what was corrected, not to compare: the questions were of SimpleQA Verified, wigolo ran without the models
that its setup installs, and what was counted is whether the answer was in the text, not whether a model got it right. The same questions to both, over MCP, one search per question and 12 seconds between searches, in random order. wigolo ran
two ways: reading 3 pages, its maximum, at the usual depth, and as it comes, which opens none. Its cache was skipped, and Miga had none.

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
  recovers sooner when the network comes back. The 5th round is version 0.2.0.
- **Faster than before, and maybe a little worse at finding.** In the 57 questions of the last two rounds the new code was faster in 44 (p < 0.001), and 9 of 10 searches took under
  2.2 s instead of 3.2. It found 48 answers and the old one 51: all 3 of the difference were found only by the old one, which can be chance (p = 0.25). In two of them the new one had a single
  engine at hand; here it had two searches to do for each one of the old one, and so its engines were resting more often.
- **In the 4th, the computer lost its connection** during three questions, which failed for everyone and are left out. We had planned 30.
- **In the 3rd,** against wigolo reading pages, 8 answers were only in Miga's text and 1 only in wigolo's (sign test, p = 0.04); against wigolo as it comes, 9 and
  1 (p = 0.02).
- **In the 5th,** against wigolo reading pages, 7 answers were only in Miga's text and 2 only in wigolo's (p = 0.18); against wigolo as it comes, 9 and 1 (p = 0.02).
- **As it comes, wigolo is faster than Miga reading pages:** it opens none. Miga can do that too (`read_pages: false`), and then both take the same, 0.9 s. In the 1st round it brought fewer
  answers that way, 13 against 21; in the last two, 48 against 36, and 13 were only in Miga's text and 1 only in wigolo's (p = 0.002).

What to know before quoting them:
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
