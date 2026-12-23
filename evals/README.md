# evals

Three tests, from cheapest to most complete. None needs a paid API: the model that answers and the one that grades can be local.

**Does a tool pass off something else as the page?** Needs only Docker; no search engine or real site takes part:
```bash
evals/trust.py up && evals/trust.py run && evals/trust.py score -v; evals/trust.py down
```
The results are in the [README](../README.md#results). The pages are in `trust_pages.py`, each with the facts that must arrive.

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
VARIANTS="search-stack ddgs" evals/compare.sh ...      # only some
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
None published yet: the runs so far were of earlier versions, or were cut short by blocks.
