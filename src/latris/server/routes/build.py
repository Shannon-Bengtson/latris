"""Routes built from the operation's spec (``operations/specs/build.py``), as ``latris build`` is: a whole model
from one spec, in one commit (``dry_run``: what it would do, changing nothing)."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("build")
