"""The processes that parse pages load what the tests will ask of them before they close themselves in: afterwards they could not read it."""
from miga import workers

from . import processes

workers.serve = processes.serve
