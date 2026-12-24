"""Miga: web search and page reading for AI agents.

  miga                      whether it is working, and the addresses to give to an agent
  miga connect NAME...      give it to an agent (or: all); miga agents lists them
  miga disconnect NAME...   take it away, and put back what that agent had
  miga start | stop | restart
  miga log                  the last things it said
  miga uninstall            disconnect every agent and delete Miga

For programs:
  miga stdio                MCP over standard input and output
  miga serve                the service itself, in this terminal
"""
import os
import sys


def serve(watched=False):
    from . import background, home
    if os.environ.get("SEARXNG_URL"):       # in a container, or with a SearXNG of one's own
        from .server import main
        return main()
    home.load()
    home.private(home.DATA)
    from .server import main
    if watched:
        return main()
    with background.the_only_one():
        main()


def status():
    from . import background, home
    import urllib.request
    if not background.answers():
        raise background.Problem(f"Miga is not running. Start it with: miga start\nThe last thing it said: {background.told()}")
    with urllib.request.urlopen(home.address(), timeout=5) as r:
        print(r.read().decode())


def main():
    args = sys.argv[1:]
    for out in (sys.stdout, sys.stderr):        # on Windows, what goes to another program would be written in the alphabet of the system
        if out:     # there is none without a window
            out.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    if "--home" in args:        # Windows starts it from a place where no variable can be set
        at = args.index("--home")
        os.environ["MIGA_HOME"] = args[at + 1]
        del args[at:at + 2]
    from . import background
    command, rest = args[0] if args else "", args[1:]
    try:
        match command:
            case "": status()
            case "serve": serve("--watched" in rest)
            case "watch": background.watch()
            case "stdio":
                from .stdio import main as stdio
                stdio()
            case "setup":
                from .setup import setup
                setup(rest)
            case "start": background.register(); background.start(); status()
            case "stop": background.stop(); print("✓ Stopped. It starts again with: miga start")
            case "restart": background.stop(); background.start(); status()
            case "log": print(background.told(50))
            case "uninstall":
                from .setup import uninstall
                uninstall()
            case _: print(__doc__); sys.exit(0 if command in ("help", "-h", "--help") else 2)
    except background.Problem as e:
        sys.exit(f"✗ {e}")


if __name__ == "__main__":      # worker processes import this module too
    main()
