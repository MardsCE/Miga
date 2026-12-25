# For agents that work on this repository

What the project is and where each thing lives: [README.md](README.md). How it works, and why: [docs/how-it-works.md](docs/how-it-works.md).

## Do not wait longer than needed

Most of the time that agents spent here went into waiting for commands. What helped:

- **No fixed `sleep` before looking at a log.** Wait for the thing itself, with a limit:
  - a job of yours: `wait $pid`, or `timeout 300 tail --pid=$pid -f /dev/null` from another shell;
  - a line in a log: `timeout 60 sh -c 'until grep -q "^OK" run.log; do sleep 0.2; done'`;
  - Miga: `miga start` comes back when it answers, and so does `docker compose up -d --wait`.
- **What does not depend on each other, at once.** Test modules, builds and installations with a port and a folder of their own: `a & b & wait`.
- **Temporary files in memory if the disk is busy** (`cat /proc/pressure/io` on Linux): `TMPDIR=/dev/shm`. The tests of the agents took 15 s instead
  of more than 80. Keep that path short: sockets are opened inside, and their path has room for 107 bytes.
- **First the tests of what you changed**, and all of them once at the end: `.venv/bin/python -X dev -m unittest tests.test_reader`.

## What has to take its time

- The pauses in `evals/probe.py`, `evals/compare.sh` and `evals/cost.py`: without them the search engines block this network, and then nothing that is measured counts.
- The minutes at rest in `evals/cost.py`: what a service does while nobody asks is only seen by waiting.
- `tests/test_rest.py`: it looks for what wakes up while nobody asks.
