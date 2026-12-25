"""Every test, each class in a process of its own and several at once:

  python -m tests [-j HOW MANY AT ONCE] [tests.test_reader tests.test_agents.Files ...]

It says the same as `python -m unittest discover -t . tests`, which is still there, and much sooner: most tests wait for something, and one at a time
all of those waits add up. What they write goes to memory where the system has room there, because a busy disk makes every small file wait.
"""
import argparse
import concurrent.futures
import contextlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# These check that something takes no longer than it should, by tenths of a second. They go at the end, with nothing else at work: next to others, a slow
# machine fails them for no reason, and with a wider margin they would not notice what they are there for.
ALONE = ("tests.test_reader.Limits", "tests.test_reader.Tables", "tests.test_search.SearchTest", "tests.test_workers.Bounds")
TIMEOUT = 600       # seconds for one class; the slowest takes less than one minute


def classes(suite):
    """The names of the classes in there, and how many tests each one has."""
    found = {}
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            for name, n in classes(test).items():
                found[name] = found.get(name, 0) + n
        else:       # one that cannot be imported is here too, and running it by its name tells why
            broken = type(test).__name__ == "_FailedTest"
            name = test._testMethodName if broken else f"{type(test).__module__}.{type(test).__qualname__}"
            found[name] = found.get(name, 0) + 1
    return found


@contextlib.contextmanager
def elsewhere():
    """What to tell the tests so that they write in memory, where there is a folder for it. The one that Docker gives has 64 MB, which is not enough."""
    folder = Path("/dev/shm")
    if sys.platform != "linux" or not os.access(folder, os.W_OK | os.X_OK) or shutil.disk_usage(folder).free < 2 << 30:
        yield {}
        return
    # Its name is short because sockets are opened inside, and the path of a socket has room for 107 bytes.
    with tempfile.TemporaryDirectory(prefix="m", dir=folder, ignore_cleanup_errors=True) as short:
        yield {"TMPDIR": short}


def run(name, more):
    began = time.monotonic()
    # With the same options as this Python, such as -X dev.
    command = [sys.executable, *subprocess._args_from_interpreter_flags(), "-m", "unittest", name]
    try:
        p = subprocess.run(command, cwd=ROOT, env={**os.environ, **more}, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", timeout=TIMEOUT)
        said, well = p.stdout, p.returncode == 0
    except subprocess.TimeoutExpired as e:
        said, well = f"{(e.stdout or b'').decode(errors='replace')}\nERROR: {name} did not end in {TIMEOUT} s", False
    ran = re.findall(r"^Ran (\d+) tests? in ", said, re.M)
    skipped = re.findall(r"^OK \(skipped=(\d+)\)|^FAILED \(.*?skipped=(\d+)", said, re.M)
    return name, well, int(ran[-1]) if ran else 0, sum(int(a or b) for a, b in skipped), time.monotonic() - began, said


def main():
    parser = argparse.ArgumentParser(prog="python -m tests", description=__doc__.split("\n")[0])
    parser.add_argument("names", nargs="*", help="modules, classes or tests; all of them if there is none")
    # Half as many as processors: most classes open several processes of their own, and what Miga gives a page is measured in seconds.
    parser.add_argument("-j", type=int, default=max(2, min(16, (os.process_cpu_count() or 2) // 2)), help="how many classes at once (%(default)s here)")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    loader = unittest.TestLoader()
    if args.names:
        wanted = dict.fromkeys(args.names, 0)
        for name in wanted:
            wanted[name] = loader.loadTestsFromName(name).countTestCases()
    else:
        wanted = classes(loader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT)))
        assert not (gone := set(ALONE) - set(wanted)), f"in ALONE, but there is no such class: {gone}"
    began, failed, total, skipped = time.monotonic(), [], 0, 0

    def every(more):
        with concurrent.futures.ThreadPoolExecutor(args.j) as pool:
            # Those with more tests go first, so that no long one is left alone at the end.
            together = sorted((n for n in wanted if n not in ALONE), key=wanted.get, reverse=True)
            for work in concurrent.futures.as_completed([pool.submit(run, name, more) for name in together]):
                yield work.result()
        for name in wanted:
            if name in ALONE:
                yield run(name, more)
    with elsewhere() as more:
        for name, well, ran, missed, took, said in every(more):
            total, skipped = total + ran, skipped + missed
            if well and ran == wanted[name]:
                print(f"ok    {took:5.1f} s  {ran:3} {name}", flush=True)
                continue
            failed.append(name)
            print(f"{said}\nFAIL  {took:5.1f} s  {name}: {ran} of its {wanted[name]} tests ran", flush=True)
    print(f"\nRan {total} tests in {time.monotonic() - began:.1f}s, {args.j} classes at once\n")
    # All of them, or it does not count: a class that ends before its time would look like one that went well.
    print(f"FAILED ({', '.join(failed)})" if failed else f"OK{f' (skipped={skipped})' if skipped else ''}")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
