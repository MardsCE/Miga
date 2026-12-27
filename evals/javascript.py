"""What `MIGA_BROWSER=1` changes: each page of a list is read without a browser and with it, and a model that does not know which is which says what arrived.

  uv run evals/javascript.py read [N/M]     the part N of M of the pages, into runs/javascript/ (each part opens its own browser)
  uv run evals/javascript.py judge          with the model of evals/.env (MODEL and MODEL_URL): it is only told the address and what an agent would get
  uv run evals/javascript.py save           what is published: javascript_pages.json, without the text of the pages

The pages are those of javascript_pages.json, whose sets are: "tuned", those with which the rules were adjusted, and "fresh", chosen before seeing any result."""
import asyncio
import json
import os
import random
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PAGES, OUT = ROOT / "evals/javascript_pages.json", ROOT / "runs/javascript"
ASK = """An agent asked a tool to read a web page. You get the address and what the tool answered. Judge only whether what that address is about arrived.

A: the main content of that address is there, or its beginning when it is long.
B: some of that content is there, but the main part is missing.
C: none of that content is there: an error, only menus, only a generic description of the site, a notice, a cookie banner, a login form, an empty application.

Address: {url}
Answer of the tool:
<<<
{text}
>>>
Reply with a single letter: A, B or C."""


async def read(part, parts):
    from miga import reader as r
    from miga.search import Cache
    pages, got = json.loads(PAGES.read_text())[part - 1::parts], []
    ways = {way: r.Reader(Cache(":memory:", "pages", 3600), workers=1, browser=b) for way, b in (("without", "0"), ("with", os.environ.get("MIGA_BROWSER", "1")))}
    for p in pages:
        row = {"url": p["url"], "set": p["set"]}
        for way, reader in ways.items():
            t = time.monotonic()
            try:
                d = await reader.page(p["url"])
                row[way] = {"text": d["content"], "notes": r.caveats(d), "via": d["via"]}
            except r.Failure as e:
                row[way] = {"text": "", "error": str(e)}
            row[way]["seconds"] = round(time.monotonic() - t, 1)
        got.append(row)
        print(f"{row['without']['seconds']:5} {len(row['without']['text']):7}  {row['with']['seconds']:5} {len(row['with']['text']):7}  {row['with'].get('via', 'error'):8}{p['url'][:90]}", flush=True)
    for reader in ways.values():
        await reader.close()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"read-{part}-{parts}.json").write_text(json.dumps(got, indent=1, ensure_ascii=False))


def seen(x):
    """What an agent gets, without what would tell which way it is."""
    notes = [re.sub(r" ?In a browser: .*", "", n) for n in x.get("notes", ())]
    return f"[ERROR: {re.sub(r'. In a browser: .*', '', x['error'])}]" if "error" in x else "\n".join([*notes, x["text"][:5000]])


async def judge():
    env = dict(line.split("=", 1) for line in (ROOT / "evals/.env").read_text().splitlines() if "=" in line and not line.startswith("#")) | dict(os.environ)
    rows = [row for f in sorted(OUT.glob("read-*.json")) for row in json.loads(f.read_text())]
    jobs = [(row, way) for row in rows for way in ("without", "with")]
    random.Random(1).shuffle(jobs)
    gate = asyncio.Semaphore(4)

    def say(prompt):
        body = {"model": env["MODEL"], "temperature": 0, "max_tokens": 4, "messages": [{"role": "user", "content": prompt}], "chat_template_kwargs": {"enable_thinking": False}}
        with urllib.request.urlopen(urllib.request.Request(env["MODEL_URL"] + "/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=180) as r:
            return json.load(r)["choices"][0]["message"]["content"].strip()[:1]

    async def one(row, way):
        async with gate:
            x = row[way]
            x["verdict"] = "error" if "error" in x else {"A": "content", "B": "part"}.get(await asyncio.to_thread(say, ASK.format(url=row["url"], text=seen(x))), "not")
            if x["verdict"] in ("part", "not") and x["notes"]:
                x["verdict"] += ", warned"
    await asyncio.gather(*(one(*j) for j in jobs))
    (OUT / "judged.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    table(rows)


def table(rows):
    for kind in dict.fromkeys(r["set"] for r in rows):
        mine = [r for r in rows if r["set"] == kind]
        print(f"\n{kind}: {len(mine)} pages")
        for v in ("content", "part", "part, warned", "error", "not, warned", "not"):
            print(f"  {v:14}" + "".join(f"{sum(r[way]['verdict'] == v for r in mine):6}" for way in ("without", "with")))
        drawn = sorted(r["with"]["seconds"] for r in mine if r["with"]["seconds"] > r["without"]["seconds"] + 1)
        print(f"  slower by more than 1 s: {len(drawn)}; with the browser, half of them in {drawn[len(drawn) // 2] if drawn else 0} s")


def save():
    rows = json.loads((OUT / "judged.json").read_text())
    PAGES.write_text("[\n" + ",\n".join(json.dumps({"url": r["url"], "set": r["set"], "without": r["without"]["verdict"], "with": r["with"]["verdict"]}, ensure_ascii=False) for r in rows) + "\n]\n")


if __name__ == "__main__":
    action, *rest = sys.argv[1:] or [""]
    if action == "read":
        asyncio.run(read(*map(int, (rest or ["1/1"])[0].split("/"))))
    elif action == "judge":
        asyncio.run(judge())
    elif action == "save":
        save()
    else:
        sys.exit(__doc__)
