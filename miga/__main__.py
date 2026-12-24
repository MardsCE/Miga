import sys


def main():
    args = sys.argv[1:]
    if args[:1] == ["stdio"]:           # and the address of the service, if it is not the usual one
        from .stdio import main
        main(*args[1:])
    elif args[:1] in (["agents"], ["connect"], ["disconnect"]):
        from .agents import main
        sys.exit(main(args))
    else:
        from .server import main
        main()


if __name__ == "__main__":      # worker processes import this module too
    main()
