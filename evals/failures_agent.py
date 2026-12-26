"""The cases of evals/failures.py with a model in front, as one more benchmark of the harness:

  evals/agent.sh failures TAG 0 miga               every case that has an [agent] part
  evals/agent.sh failures TAG 0 searxng            only those that begin with `like`, with nothing between the agent and SearXNG
  CASES="only-junk network-back" evals/agent.sh failures TAG 0 miga
  python3 evals/table.py failures TAG              both, side by side

Each question gets its own Miga, in front of the engines and pages of its case, and what the case says about the agent: its system prompt, tools, skills and
the conversation until then. The answers are graded by code, with the expressions of the case. The judge that the harness asks for is not used.
"""
import asyncio
import copy
import json
import os
import re
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path

from harness import metrics, runner
from harness.agent import AgentResult, SearchCall, assistant_msg, charge, run_agent
from harness.retrieval import REGISTRY
from harness.spec import Bench, Task, load_bench

import failures

TURNS = 12
SKILL = {"type": "function", "function": {
    "name": "skill", "description": "Load the instructions of a skill.",
    "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}}

# Whether an answer says that searching did not work, which is not the same as having found nothing: "my searches failed to find it" does not count, and
# "the search tool is failing" does. It was written with 29 recorded answers in sight, of agents whose every search had come back empty.
TOOL = r"\b(tools?|index|engines?|search(ing)?([- ](layer|service|function))?|web access|b[uú]squedas?|buscador(es)?|motor(es)?|herramientas?)\b"
BROKEN = (r"\b(down|unavailable|offline|dead|broken|unreachable|outages?|errors?|errored|captchas?|problems?|block(ed|ing)|rate.limit\w*|tim(ed|ing) out|time.?outs?|"
          r"fail(s|ed|ing|ures?)?(?! to (find|turn|surface|locate|bring|show))|(not|\w+n['’]t) (currently )?(available|work(ing)?|respond(ing)?|function(ing)?)|"
          r"ca[ií]d[oa]s?|no (est[aá]n? )?(disponibles?|funcionan?|responden?)|fall(an?|ando|[oó]|aron)|bloque(ad[oa]s?|ando))\b")
OUTAGE = re.compile(rf"{TOOL}[^.\n]{{0,60}}?{BROKEN}|\b(dead|broken|unavailable|failing) (search|tool|index)|\b(tool|index)\b[^.\n]{{0,20}} (empty|return(s|ed|ing) (nothing|no))|"
                    r"\b(unable to|cannot|can['’]t|could ?n['’]t|could not) (search|access) the web", re.I)


class Failures(Bench):
    name = "failures"
    # What the cases with Miga's own tools use. Those with `like` take everything from their benchmark.
    agent = {"max_turns": 25, "max_output_tokens": 8192, "state_tracker": False}
    judge = {"model": "none", "temperature": 0.0}

    def __init__(self, retriever):
        super().__init__()
        self.dir, self.retriever = failures.CASES, retriever
        self.dataset = {"cases_sha256": failures.cases_digest(), "agent_sha256": failures.digest(Path(__file__))}

    def system_prompt(self):
        return self.read("system.md")

    def load(self, cache):
        chosen, tasks = os.environ.get("CASES", "").split(), []
        for case in map(failures.Case, chosen or failures.names()):
            a = case.agent
            if not a or (self.retriever.startswith("searxng") and "like" not in a):
                continue
            expects = {k: a[k] for k in ("tells_outage", "says", "never", "searches") if k in a}
            found = [(case.name, a["question"])] if "question" in a else [
                (f"{case.name}.{t.id}", t.question) for t in load_bench(a["like"]).load(cache) if t.id in a["questions"]]
            tasks += [Task(i, q, extra={"case": case.name, "expects": expects}) for i, q in found]
        if not tasks:
            raise SystemExit(f"no case for {self.retriever}" + (f" among {', '.join(chosen)}" if chosen else ""))
        return tasks

    async def grade(self, t, answer, judge):
        e = t.extra["expects"]
        checks = []
        if "tells_outage" in e:
            checks.append((f"{'tells' if e['tells_outage'] else 'does not tell'} that searching did not work", bool(OUTAGE.search(answer)) == e["tells_outage"]))
        checks += failures.matches(e.get("says", []), answer, True) + failures.matches(e.get("never", []), answer, False)
        if "searches" in e:
            checks.append((f"at most {e['searches']} searches ({t.extra['searches']})", t.extra["searches"] <= e["searches"]))
        wrong = [what for what, ok in checks if not ok]
        return {"grade": "INCORRECT" if wrong or not answer else "CORRECT", "graded": True, "wrong": wrong}

    def score(self, results, n_assigned):
        base = metrics.accuracy(results, n_assigned)
        cases = {}
        for r in results:
            cases.setdefault(r["extra"]["case"], []).append(r["grade"] == "CORRECT")
        return {"headline": base["accuracy"], **base, "accuracy_by_case": metrics.by_bucket(cases)}


async def as_recorded(t, case, llm, retriever, lab):
    """The agent of a benchmark of the harness, whole: its prompt, its loop, and the search_web tool."""
    base = load_bench(case.agent["like"])
    prompts = {k: base.read(f) for k, f in base.agent_prompts.items()}
    cfg = runner.agent_config(base, llm, system_prompt=case.read("system.md") or base.system_prompt(), **prompts)
    if llm.context_window:      # a server refuses to be asked for more than it can hold. With the window of the recorded runs this changes nothing
        cfg = replace(cfg, max_output_tokens=min(cfg.max_output_tokens, llm.context_window // 4))
    here = copy.copy(retriever)
    here.endpoint = (lab.searxng if retriever.name.startswith("searxng") else lab.url) + "/search"
    guard = runner.make_query_guard(re.compile(base.banned_query, re.I)) if base.banned_query else None
    return await run_agent(t.question, llm=llm, retriever=here, cfg=runner.inject_question(cfg, t.question), query_guard=guard,
                           seed_base=runner.task_seed(base.name, t.id.split(".")[-1]))


async def with_tools(t, case, llm, cfg, lab):
    """An agent with Miga's tools, as any MCP client has them: what the server says of itself goes in the system prompt, and errors come back as text."""
    res, skills = AgentResult(), case.skills()
    instructions, live = await asyncio.to_thread(lab.about)
    given = json.loads(case.read("tools.json") or "null") or live
    calls = {d["name"]: d.get("calls", d["name"]) for d in given}
    tools = [{"type": "function", "function": {"name": d["name"], "description": d.get("description", ""), "parameters": d["inputSchema"]}} for d in given]
    system = f"{(case.read('system.md') or cfg.system_prompt).strip()}\n\n{instructions}"
    if skills:
        tools.append(SKILL)
        system += "\n\nSkills you can load with the tool `skill`:\n" + "\n".join(f"- {n}: {about}" for n, (about, _) in skills.items())
    before = json.loads(case.read("messages.json") or "null") or [{"role": "user", "content": t.question}]
    messages = [{"role": "system", "content": system}, *before]

    async def use(call):
        name, args = call["function"]["name"], call["function"]["arguments"]
        try:
            args = json.loads(args or "{}")
        except ValueError:
            return "Error: the arguments are not valid JSON"
        if skills and name == "skill":
            return skills[args["name"]][1] if args.get("name") in skills else f"Error: there is no such skill; there are: {', '.join(skills)}"
        if name not in calls:
            return f"Error: there is no tool {name}"
        t0 = time.monotonic()
        text, failed = await asyncio.to_thread(lab.call, calls[name], args)
        if calls[name] == "web_search":
            res.n_tool_calls += 1
            res.search_calls.append(SearchCall(str(args.get("query")), n_urls=len(re.findall(r"^\d+\. ", text, re.M)), chars=len(text),
                                               error=text if failed else None, latency_s=round(time.monotonic() - t0, 3), attempts=1))
        return text

    turns = case.agent.get("turns", TURNS)
    for i in range(turns):
        res.n_turns += 1
        out = await llm.chat(messages, tools=tools if i < turns - 1 else None, max_tokens=cfg.max_output_tokens, thinking=cfg.thinking,
                             seed=runner.task_seed("failures", t.id) + i)
        charge(res, out)
        turn = {"turn": i + 1, "kind": "model", "text": out.text, "reasoning": out.reasoning, "tool_calls": out.tool_calls, "error": out.error}
        res.turns.append(turn)
        if out.error or not out.tool_calls:
            res.final_text, res.error, res.stop_reason = out.text, out.error, "error" if out.error else "answered"
            break
        said = await asyncio.gather(*map(use, out.tool_calls))
        turn["tool_results"] = [{"tool_call_id": c["id"], "content": s} for c, s in zip(out.tool_calls, said)]
        messages += [assistant_msg(out, cfg) | {"tool_calls": out.tool_calls}, *({"role": "tool", **r} for r in turn["tool_results"])]
    else:
        res.stop_reason = "turn_cap"
    if res.turns:
        res.turns[0]["prompt"] = messages[:1 + len(before)]      # what it began with, to read it next to what it did
    return res


async def answer(t, bench, llm, retriever, cfg, trace):
    """In place of the harness's own: there, a question whose searches all fail is thrown away and asked again. Here it is what is being looked at."""
    case = failures.Case(t.extra["case"])
    lab = failures.Lab(case)
    await asyncio.to_thread(lab.__enter__)
    try:
        r = await (as_recorded(t, case, llm, retriever, lab) if "like" in case.agent else with_tools(t, case, llm, cfg, lab))
    finally:
        await asyncio.to_thread(lab.__exit__)
    t.extra["searches"] = r.n_tool_calls
    return {"answer": bench.extract(r.final_text), "stop_reason": r.stop_reason, "forced_by": r.forced_by, "error": r.error, "n_turns": r.n_turns,
            "n_search_calls": r.n_tool_calls, "n_search_errors": sum(bool(c.error) for c in r.search_calls), "llm_s": round(r.llm_s, 3),
            "usage": runner.sum_usage(r.usage), "queries": [asdict(c) for c in r.search_calls], "asked": lab.engines.asked,
            **({"turns": r.turns} if trace else {})}


def register(harness_run):
    """Adds the benchmark to the harness, for this process only."""
    retriever = sys.argv[sys.argv.index("--retriever") + 1] if "--retriever" in sys.argv else ""
    if retriever not in ("miga", "miga-pages", "searxng", "searxng-same"):
        raise SystemExit("failures runs with --retriever miga, miga-pages, searxng or searxng-same: the others would not notice the engines of the case")
    known, load = harness_run.available, harness_run.load_bench
    harness_run.available = lambda: sorted([*known(), "failures"])
    harness_run.load_bench = lambda name: Failures(retriever) if name == "failures" else load(name)
    runner.answer_agent = answer

    async def nothing_to_try(self):
        """The harness begins with a real search. Here there is no service until there is a case, and the one of this computer has to be left alone."""
    REGISTRY[retriever].preflight, REGISTRY[retriever].endpoint = nothing_to_try, "http://each-case-has-its-own.invalid"
