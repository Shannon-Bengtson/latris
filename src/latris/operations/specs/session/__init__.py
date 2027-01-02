"""The ``session`` group's operations (``latris session …``, ``/api/provenance/sessions``): one module per
command, each found by this package. A new session command is a new module here (and its operation a new
module in ``operations/sessions/``); nothing in this file or the modules beside it changes for it. What
every module shares is declared here: the step, the route's base, the help of the arguments they all take
and the names of the things the parity fixture writes (``tests/test_operation_parity.py``).
Design: docs/engineering/SESSIONS.md.
"""

from __future__ import annotations

import importlib
import pkgutil

STEP = "references"
BASE = "/api/provenance/sessions"

SESSION_HELP = "The session: its ID (or the start of it) or its title."
ACTIVITY_HELP = "The activity: its ID (or the start of it), its title, or its number in the session."

# What the parity fixture writes, by the names the examples use.
EXAMPLE_SESSION = "session_01000000000000000000000001"  # an open, named session with two participants
EXAMPLE_PARTICIPANT = "Ana"  # one of them
EXAMPLE_ACTIVITY = "activity_01000000000000000000000001"  # open, a probability with reasons optional; one answer
EXAMPLE_PRIVATE_SESSION = "session_01000000000000000000000002"  # another, with an activity still to reveal:
EXAMPLE_PRIVATE_ACTIVITY = "activity_01000000000000000000000002"  # private-then-reveal, answered, not revealed

# Every module of this package declares its operations on import, in the modules' alphabetical order.
for _info in pkgutil.iter_modules(__path__):
    importlib.import_module(f"{__name__}.{_info.name}")
