import sys

if __name__ == "__main__":      # worker processes import this module too
    if sys.argv[1:] == ["stdio"]:
        from .stdio import main
    else:
        from .server import main
    main()
