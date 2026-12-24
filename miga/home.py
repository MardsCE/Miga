"""Where Miga keeps what it writes when it runs without Docker, on Windows, macOS and Linux.

  ~/.miga/                 or the folder in MIGA_HOME
    app/VERSION/           Miga and the Python packages it needs
    searxng/COMMIT/        SearXNG as its authors publish it, unmodified
    searxng/temp-.../      its notes, only while Miga runs
    data/                  the cache
    log/                   what the service prints
"""
import os
from pathlib import Path

HOME = Path(os.environ.get("MIGA_HOME") or Path.home() / ".miga")
APP, SEARXNG, DATA, LOG = HOME / "app", HOME / "searxng", HOME / "data", HOME / "log"
