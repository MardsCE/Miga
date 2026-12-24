"""With nobody asking, the service sleeps. And what Uvicorn used to check ten times a second still works: when to stop, and the date."""
import email.utils
import http.client
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

# In a process of its own, as when it is installed: nothing else runs in it, and it can be sent a signal.
SERVICE = """if 1:
    import asyncio, signal, socket, sys, threading, httpx
    from miga import server as s
    from miga.reader import Reader
    from miga.search import Cache, Scheduler, Search
    from tests.test_reader import PAGE, reply
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: reply(PAGE)))
    service = s.Service(Search(Scheduler({"a": 0}), Cache(":memory:", "searches", 3600), None), Reader(Cache(":memory:", "pages", 3600), http))
    service.reader.workers.rest = .2
    service.reader.workers.warm = lambda: asyncio.sleep(0)      # some of these tests end before the processes that parse pages would be open
    listening = socket.socket()
    listening.bind(("127.0.0.1", 0))
    server = s.Server(service.app())
    print(listening.getsockname()[1], flush=True)
    signal.signal(signal.SIGINT, signal.default_int_handler)        # a shell starts what it leaves in the background without it
    how = {"should_exit": lambda: setattr(server, "should_exit", True),
           "signal": lambda: signal.pthread_kill(threading.get_ident(), signal.SIGTERM)}      # one that does not interrupt the thread that sleeps
    if sys.argv[1:]:
        threading.Timer(1.5, how[sys.argv[1]]).start()
    server.run([listening])
    print("closed", flush=True)"""


def turns(pid):
    """How many times the threads of a process have gone back to sleep."""
    count = {}
    for f in Path(f"/proc/{pid}/task").glob("*/status"):
        count[f.parent.name] = int(f.read_text().split("\nvoluntary_ctxt_switches:")[1].split()[0])
    return count


class Rest(unittest.TestCase):
    def start(self, *args):
        p = subprocess.Popen([sys.executable, "-c", SERVICE, *args], stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.port = int(p.stdout.readline())
        return p

    def ask(self, path):
        for _ in range(400):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
            try:
                c.request("GET", path)
                r = c.getresponse()
                return r, r.read()
            except ConnectionRefusedError:      # not listening yet
                time.sleep(.05)
            finally:
                c.close()
        self.fail("it did not start")

    @unittest.skipUnless(Path("/proc/self/task").exists(), "counts them in /proc")
    def test_nothing_wakes_up_while_nobody_asks(self):
        p = self.start()
        self.assertEqual(self.ask("/read?url=https://x.test/")[0].status, 200)       # it also has to rest after working
        for _ in range(10):         # until what was left to close is closed. A slow machine takes longer, but it does not wake up more often
            before = turns(p.pid)
            time.sleep(2)
            woken = {t: n - before.get(t, 0) for t, n in turns(p.pid).items() if n > before.get(t, 0)}
            if sum(woken.values()) < 4:
                return
        self.fail(f"in 2 seconds, each thread woke up: {woken}")

    @unittest.skipIf(os.name == "nt", "Windows has no such signals")
    def test_it_stops_when_told(self):
        for how in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(how):
                p = self.start()
                self.ask("/")
                time.sleep(.3)      # by now it sleeps with nothing to wake it up
                p.send_signal(how)
                self.assertEqual(p.wait(20), -how)

    @unittest.skipIf(os.name == "nt", "Windows has no such signals")
    def test_it_stops_when_another_thread_is_told(self):
        for how, code in (("should_exit", 0), ("signal", -signal.SIGTERM)):
            with self.subTest(how):
                self.assertEqual(self.start(how).wait(30), code)

    def test_the_date_is_the_one_of_the_answer(self):
        self.start()
        for _ in range(2):
            date = email.utils.parsedate_to_datetime(self.ask("/")[0].headers["date"]).timestamp()
            self.assertLess(abs(time.time() - date), 2)
            time.sleep(2.5)


if __name__ == "__main__":
    unittest.main()
