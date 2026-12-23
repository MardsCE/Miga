# evals

Three tests, from cheapest to most complete. None needs a paid API: the model that answers and the one that grades can be local.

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

## Results
**100 real pages** (22 December 2026, code of commit `3749941`). The rules were written down before opening any page:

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
