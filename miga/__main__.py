"""Miga: web search and page reading for AI agents.

  miga                      whether it is working, and the addresses to give to an agent
  miga connect NAME...      give it to an agent (or: all); miga agents lists them
  miga disconnect NAME...   take it away, and put back what that agent had
  miga start | stop | restart
  miga log                  the last things it said
  miga browser on | off     read the pages that need JavaScript too, with the Chrome, Edge or Brave of this computer. It is off until you ask
  miga uninstall            disconnect every agent and delete Miga

For programs:
  miga stdio                MCP over standard input and output
  miga serve                the service itself, in this terminal
"""
import contextlib
import os
import sys


def serve(watched=False):
    from . import background, home
    if os.environ.get("SEARXNG_URL"):       # in a container, or with a SearXNG of one's own
        from .server import main
        return main()
    home.load()
    home.private(home.DATA)
    with contextlib.nullcontext() if watched else background.the_only_one():
        from .process import one_heap
        from .searxng import SearXNG
        one_heap()              # before `wake`, which opens a thread
        searxng = SearXNG()
        searxng.wake()          # it opens while the rest of Miga loads. If it could not, `main` tries once more and says why
        from .server import main
        main(searxng)


def status():
    from . import background, home
    if not background.answers():
        raise background.Problem(f"Miga is not running. Start it with: {home.typed()} start\nThe last thing it said: {background.told()}")
    with home.ask(home.address(), timeout=5) as r:
        print(r.read().decode())


def main():
    args = sys.argv[1:]
    for out in (sys.stdout, sys.stderr):        # on Windows, what goes to another program would be written in the alphabet of the system
        if out:     # there is none without a window
            out.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    from . import background, home
    command, rest = args[0] if args else "", args[1:]
    try:
        match command:
            case "": status()
            case "serve": serve("--watched" in rest)
            case "watch": background.watch()
            case "stdio":
                from .stdio import main as stdio
                stdio(*rest[:1])
            case "setup":
                from .setup import setup
                setup()
            case "start": background.register(); background.start(); status()
            case "stop": background.stop(); print(f"✓ Stopped. It starts again with: {home.typed()} start")
            case "restart": background.stop(); background.start(); status()
            case "log": print(background.told(50))
            case "browser":
                from .browser import switch
                switch(*rest)
            case "agents" | "connect" | "disconnect":
                from . import agents
                sys.exit(agents.main(args, home.address()))
            case "uninstall":
                from .setup import uninstall
                uninstall("--force" in rest)
            case _: print(__doc__); sys.exit(0 if command in ("help", "-h", "--help") else 2)
    except background.Problem as e:
        sys.exit(f"✗ {e}")


if __name__ == "__main__":      # worker processes import this module too
    main()
